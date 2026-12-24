"""Routes of one flow and its versions: read, save, increment, revert."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from flux_flows.core.model import Flow, FlowSchemaError, to_document, v1_limit_issues
from flux_flows.infrastructure import events, store
from flux_flows.infrastructure.store import FlowStoreError
from flux_flows.services import (
    check_net,
    dcc_nodes,
    rights,
    validate,
)
from flux_flows.ui.route_access import (
    Roots,
    ScopeBody,
    call_or_http_error,
    flow_category,
    flow_issues,
    flow_roots,
    issue_dicts,
    parse_flow_body,
    require_right,
)

router = APIRouter()


class SaveBody(BaseModel):
    flow: dict[str, Any]
    scope: str
    project: str | None = None
    base_revision: int | None = None  # None = new flow (Nouveau, Enregistrer sous)
    force: bool = False  # overwrite after a 409
    note: str = ""
    confirmed_destructive: list[str] = []  # `!` nodes the user confirmed with the slider


class IncrementBody(BaseModel):
    flow: dict[str, Any] | None = None  # None = freeze the working file as is
    scope: str
    project: str | None = None
    base_revision: int | None = None
    force: bool = False
    note: str = ""
    confirmed_destructive: list[str] = []


class RevertBody(ScopeBody):
    to_version: int


@router.get("/{name}")
async def get_flow(
    name: str, scope: str | None = None, project: str | None = None, version: int | None = None
) -> dict[str, Any]:
    """Working file (or frozen *version*) of *name*; without scope, the winning one."""
    current = await asyncio.to_thread(rights.current_rights)
    roots = flow_roots(current["user"], project)
    if scope is None:
        scope = await call_or_http_error(store.resolve, roots, name)
        if scope is None:
            raise HTTPException(status_code=404, detail={"message": f"flow {name} introuvable"})
    got = await call_or_http_error(store.read_flow, roots, scope, name, version)
    flow = got["flow"]
    dcc = None
    if flow.node_type:  # a DCC node shipped as a locked subflow, or its team copy (P6a, 03 §8)
        shipped = await asyncio.to_thread(dcc_nodes.shipped_file, name)
        dcc = {
            "node_type": flow.node_type,
            "locked": scope == "shipped",
            "team_copy": scope == "team" and shipped is not None,
        }
    return {
        "scope": scope,
        "category": flow_category(scope, name),
        "name": name,
        "version": version,
        "flow": to_document(flow),
        "state": got["state"],
        "legacy": name.startswith(store.LEGACY_PREFIX),
        "issues": v1_limit_issues(flow),
        "dcc": dcc,
    }


@router.get("/{name}/versions")
async def get_versions(name: str, scope: str, project: str | None = None) -> dict[str, Any]:
    current = await asyncio.to_thread(rights.current_rights)
    return await call_or_http_error(store.list_versions, flow_roots(current["user"], project), scope, name)


def _check_confirmed(roots: Roots, scope: str, flow: Flow, confirmed: list[str]) -> list[check_net.Issue]:
    """E_DESTRUCTIVE_UNCONFIRMED against the working file of *scope* (none = a new file)."""
    try:
        previous = store.read_flow(roots, scope, flow.name)["flow"]
    except (FlowStoreError, FlowSchemaError):
        previous = None
    return validate.unconfirmed_destructive(flow, previous, confirmed)


async def _gate_save(
    roots: Roots, scope: str, flow: Flow, confirmed: list[str], project: str | None
) -> list[check_net.Issue]:
    """409 when a `!` node was added without the slider; else the issues of *flow*."""
    refused = await asyncio.to_thread(_check_confirmed, roots, scope, flow, confirmed)
    if refused:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Des nodes destructifs doivent etre valides au curseur",
                "code": "E_DESTRUCTIVE_UNCONFIRMED",
                "issues": issue_dicts(refused),
            },
        )
    return await call_or_http_error(flow_issues, roots, scope, flow, project)


def _changed(name: str, scope: str, project: str | None, state: dict[str, Any], user: str | None) -> None:
    """WS flow_changed: an early conflict warning for the other editors (01 §10)."""
    events.emit(
        {
            "type": "flow_changed",
            "flow": name,
            "scope": scope,
            "project": project,
            "version": state.get("current"),
            "revision": state.get("revision"),
            "by": user,
        }
    )


@router.put("/{name}")
async def save(name: str, body: SaveBody) -> dict[str, Any]:
    """Enregistrer: overwrite the working file (409 on a revision conflict or an unconfirmed `!`).
    Saving with errors is allowed: state.json ``valid`` = false, the flow does not activate."""
    current = await require_right(rights.WRITE, body.scope)
    flow = parse_flow_body(body.flow, name)
    roots = flow_roots(current["user"], body.project)
    issues = await _gate_save(roots, body.scope, flow, body.confirmed_destructive, body.project)
    valid = not validate.errors(issues)
    state = await call_or_http_error(
        store.save_flow,
        roots,
        body.scope,
        flow,
        user=current["user"] or "",
        base_revision=body.base_revision,
        force=body.force,
        note=body.note,
        valid=valid,
    )
    _changed(name, body.scope, body.project, state, current["user"])
    return {"state": state, "issues": issue_dicts(issues), "valid": valid}


@router.post("/{name}/increment")
async def increment(name: str, body: IncrementBody) -> dict[str, Any]:
    """Enregistrer et incrementer: optional save, then a frozen version if the content changed."""
    current = await require_right(rights.WRITE, body.scope)
    roots = flow_roots(current["user"], body.project)
    flow, issues, valid = None, [], None
    if body.flow is not None:
        flow = parse_flow_body(body.flow, name)
        issues = await _gate_save(roots, body.scope, flow, body.confirmed_destructive, body.project)
        valid = not validate.errors(issues)
    got = await call_or_http_error(
        store.increment_flow,
        roots,
        body.scope,
        name,
        user=current["user"] or "",
        flow=flow,
        base_revision=body.base_revision,
        force=body.force,
        note=body.note,
        valid=valid,
    )
    _changed(name, body.scope, body.project, got["state"], current["user"])
    return {**got, "issues": issue_dicts(issues), "valid": got["state"].get("valid")}


@router.post("/{name}/revert")
async def revert(name: str, body: RevertBody) -> dict[str, Any]:
    current = await require_right(rights.WRITE, body.scope)
    roots = flow_roots(current["user"], body.project)

    def is_valid(flow: Flow) -> bool:
        return not validate.errors(flow_issues(roots, body.scope, flow, body.project))

    got = await call_or_http_error(
        store.revert_flow, roots, body.scope, name, body.to_version, user=current["user"] or "", validator=is_valid
    )
    _changed(name, body.scope, body.project, got["state"], current["user"])
    return got
