"""Routes of the active version of a flow: what stops the activation, activate, deactivate."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, HTTPException
from pydantic import Field

from flux_flows.infrastructure import events, store
from flux_flows.nodes import registry
from flux_flows.services import (
    rights,
    scheduler,
)
from flux_flows.ui.route_access import (
    Roots,
    ScopeBody,
    call_or_http_error,
    flow_issues,
    flow_roots,
    issue_dicts,
    require_right,
)

router = APIRouter()


def _issue_key(issue: dict[str, Any]) -> tuple[object, object, object]:
    return (issue.get("code"), issue.get("node"), issue.get("port"))


def _gate(roots: Roots, scope: str, name: str, project: str | None) -> dict[str, Any]:
    """Activation gate of 01 §8 on the frozen version ``current``: errors, warnings (with
    ``acked``), dry run. ``ready`` = what the Activer button needs (the acks it sends aside)."""
    got = store.read_flow(roots, scope, name)
    state, current = got["state"], got["state"].get("current") or 0
    out: dict[str, Any] = {
        "version": current,
        "active": bool(state.get("active")),
        "active_version": state.get("active_version"),
        "legacy": name.startswith(store.LEGACY_PREFIX),
        "errors": [],
        "warnings": [],
        "dry_run": {"ok": False, "run_id": None, "version": None},
        "destructive": [],
        "ready": False,
    }
    if not current:
        out["reason"] = "aucune version figee : Enregistrer et incrementer d'abord"
        return out
    frozen = store.read_flow(roots, scope, name, current)["flow"]
    issues = issue_dicts(flow_issues(roots, scope, frozen, project))
    ack = cast("dict[str, Any]", state.get("acked") if isinstance(state.get("acked"), dict) else {})
    acked: set[tuple[object, object, object]] = set()
    if ack.get("version") == current:
        acked = {_issue_key(a) for a in cast("list[dict[str, Any]]", ack.get("items") or [])}
    out["errors"] = [i for i in issues if i["level"] == "error"]
    out["warnings"] = [{**i, "acked": _issue_key(i) in acked} for i in issues if i["level"] == "warning"]
    done = cast("dict[str, Any]", state.get("dry_run_ok") or {})
    out["dry_run"] = {
        "ok": done.get("version") == current,
        "run_id": done.get("run_id"),
        "version": done.get("version"),
    }
    destructive: list[str] = []
    for nid, node in frozen.nodes.items():
        if node.bypass:
            continue
        spec = registry.get_node(node.type)
        if spec is not None and registry.flag_on(spec.destructive, spec, node.params):
            destructive.append(nid)
    out["destructive"] = sorted(destructive)
    out["ready"] = (
        not out["legacy"] and not out["errors"] and out["dry_run"]["ok"] and all(w["acked"] for w in out["warnings"])
    )
    return out


@router.get("/{name}/activation")
async def get_activation(name: str, scope: str, project: str | None = None) -> dict[str, Any]:
    """The three lines of the activation dialog (03 §5) for the frozen version ``current``."""
    current = await asyncio.to_thread(rights.current_rights)
    return await call_or_http_error(_gate, flow_roots(current["user"], project), scope, name, project)


class ActivateBody(ScopeBody):
    # Warnings read: {code, node, port}, for the version `current`.
    acked: list[dict[str, Any]] = Field(default_factory=list[dict[str, Any]])


@router.post("/{name}/activate")
async def activate(name: str, body: ActivateBody) -> dict[str, Any]:
    """Activate the frozen version ``current`` (01 §8): refused for legacy_* flows (v1
    publish until P8), without a frozen version, with errors, with unacknowledged
    warnings or without a dry run passed on that version (409 ``gate``). The acks sent
    are kept in state.json for this version. The last elapsed Schedule slot is noted."""
    current = await require_right(rights.WRITE, body.scope)
    roots = flow_roots(current["user"], body.project)
    if name.startswith(store.LEGACY_PREFIX):
        raise HTTPException(
            status_code=409,
            detail={"message": "un flow legacy_* ne s'active pas : le publish tourne encore sur les actions v1"},
        )
    gate = await call_or_http_error(_gate, roots, body.scope, name, body.project)
    version = gate["version"]
    if not version:
        raise HTTPException(status_code=409, detail={"message": gate.get("reason"), "gate": gate})
    sent = {_issue_key(a) for a in body.acked}
    missing: list[dict[str, Any]] = []
    for warning in gate["warnings"]:
        if not warning["acked"] and _issue_key(warning) not in sent:
            missing.append(warning)
    problems: list[str] = []
    if gate["errors"]:
        problems.append(f"{len(gate['errors'])} erreur(s) : corrige puis incremente")
    if missing:
        problems.append(f"{len(missing)} avertissement(s) a lire")
    if not gate["dry_run"]["ok"]:
        problems.append(f"essai a blanc a reussir sur v{version}")
    if problems:
        raise HTTPException(status_code=409, detail={"message": f"v{version} : " + ", ".join(problems), "gate": gate})
    root = cast("Path", roots[body.scope])
    items: list[dict[str, Any]] = []
    for warning in gate["warnings"]:
        items.append({"code": warning["code"], "node": warning.get("node"), "port": warning.get("port")})

    def finish() -> dict[str, Any]:
        def ack(state: dict[str, Any]) -> bool:
            state["acked"] = {"version": version, "items": items}
            return True

        store.update_state(root, name, ack)
        state = store.set_active(roots, body.scope, name, True, user=current["user"] or "")
        frozen = store.read_flow(roots, body.scope, name, state["active_version"])["flow"]
        scheduler.note_activation(root, name, frozen)
        return state

    state = await call_or_http_error(finish)
    scheduler.request_refresh()
    events.emit(
        {
            "type": "activation",
            "flow": name,
            "scope": body.scope,
            "project": body.project,
            "active": True,
            "version": state["active_version"],
            "by": current["user"],
        }
    )
    return state


@router.post("/{name}/deactivate")
async def deactivate(name: str, body: ScopeBody) -> dict[str, Any]:
    current = await require_right(rights.WRITE, body.scope)
    state = await call_or_http_error(
        store.set_active, flow_roots(current["user"], body.project), body.scope, name, False, user=current["user"] or ""
    )
    scheduler.request_refresh()
    events.emit(
        {
            "type": "activation",
            "flow": name,
            "scope": body.scope,
            "project": body.project,
            "active": False,
            "version": state.get("active_version"),
            "by": current["user"],
        }
    )
    return state
