"""Routes that move a flow as a whole: copy, relocate, unlock, delete."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from flux_flows.infrastructure import events, page_store, store
from flux_flows.services import (
    dcc_nodes,
    page_inputs,
    rights,
    scheduler,
)
from flux_flows.ui.route_access import ScopeBody, call_or_http_error, flow_roots, page_roots, require_right

router = APIRouter()


class CopyBody(BaseModel):
    from_scope: str
    to_scope: str
    project: str | None = None
    new_name: str | None = None


@router.post("/{name}/copy")
async def copy(name: str, body: CopyBody) -> dict[str, Any]:
    """Enregistrer sous to another scope / name, or unlock a shipped flow (copy to team, Team TD)."""
    action = rights.ADMIN if body.from_scope == "shipped" and body.to_scope == "team" else rights.WRITE
    current = await require_right(action, body.to_scope)

    got = await call_or_http_error(
        store.copy_flow,
        flow_roots(current["user"], body.project),
        name,
        body.from_scope,
        body.to_scope,
        user=current["user"] or "",
        new_name=body.new_name,
    )
    dcc_nodes.reset_cache()
    if body.from_scope == "shipped" and name.startswith(store.EXAMPLE_PREFIX):
        got["pages"] = await asyncio.to_thread(_example_pages, got["name"], body.to_scope, body.project, current)
    return got


def _example_pages(name: str, to_scope: str, project: str | None, current: dict[str, Any]) -> list[dict[str, Any]]:
    """A duplicated example: each TOOL page its InputsPageReader reads and that
    the project / team does not have yet is created from the shipped template, so its
    buttons show in TOOL. Project page for a project or perso flow, team page for a team
    flow (or without a project). Never overwrites a page; without the right, says so."""
    roots = page_roots(project)
    flow = store.read_flow(flow_roots(current["user"], project), to_scope, name)["flow"]
    scope = "team" if to_scope == "team" or not project else "project"
    out: list[dict[str, Any]] = []
    named: set[str] = set()
    for _, node in page_inputs.page_nodes(flow):
        named.add(str(node.params.get("page") or ""))
    for page_id in sorted(named - {""}):
        if page_store.resolve(roots, page_id) is not None:
            out.append({"page": page_id, "status": "exists"})
            continue
        shipped = roots.get("shipped")
        if shipped is None or not page_store.page_file(shipped, page_id).is_file():
            out.append({"page": page_id, "status": "missing"})
            continue
        if not rights.allowed(current, rights.ADMIN, scope):
            out.append({"page": page_id, "status": "no_right", "scope": scope})
            continue
        page = page_store.read_page(roots, "shipped", page_id)["page"]
        page_store.save_page(roots, scope, page, user=current["user"] or "")
        events.emit(
            {
                "type": "page_changed",
                "page": page_id,
                "scope": scope,
                "project": project,
                "rev": None,
                "by": current["user"],
            }
        )
        out.append({"page": page_id, "status": "created", "scope": scope})
    return out


class RelocateBody(BaseModel):
    from_scope: str
    to_scope: str
    project: str | None = None
    new_name: str | None = None


# The description is a string, not a docstring: the API text keeps its decision number.
@router.post(
    "/{name}/relocate",
    description="Rename (same scope) or Changer de portee (ADR 0069): versions and state go along,\n"
    "the flow arrives inactive, the old one goes to the trash. Write rights on both scopes.",
)
async def relocate(name: str, body: RelocateBody) -> dict[str, Any]:
    await require_right(rights.WRITE, body.from_scope)
    current = await require_right(rights.WRITE, body.to_scope)
    roots = flow_roots(current["user"], body.project)
    got = await call_or_http_error(
        store.relocate_flow,
        roots,
        name,
        body.from_scope,
        body.to_scope,
        user=current["user"] or "",
        new_name=body.new_name,
    )
    scheduler.request_refresh()
    events.emit(
        {
            "type": "activation",
            "flow": name,
            "scope": body.from_scope,
            "project": body.project,
            "active": False,
            "version": None,
            "by": current["user"],
        }
    )
    return got


@router.post("/{name}/unlock")
async def unlock(name: str, body: ScopeBody) -> dict[str, Any]:
    """Deverrouiller a shipped flow or DCC node (decision 19, 03 §8): a team copy of the same
    name that replaces it for the whole team (Team TD). DELETE of the copy = Revenir au defaut."""

    current = await require_right(rights.ADMIN, "team")
    got = await call_or_http_error(
        store.copy_flow, flow_roots(current["user"], body.project), name, "shipped", "team", user=current["user"] or ""
    )
    dcc_nodes.reset_cache()
    events.emit(
        {
            "type": "flow_changed",
            "flow": name,
            "scope": "team",
            "project": None,
            "version": got["state"].get("current"),
            "revision": got["state"].get("revision"),
            "by": current["user"],
        }
    )
    return got


@router.delete("/{name}")
async def delete(name: str, scope: str, project: str | None = None) -> dict[str, Any]:
    """To <scope>/_trash/; on a team copy of a shipped flow = Revenir au defaut."""

    current = await require_right(rights.WRITE, scope)
    got = await call_or_http_error(
        store.delete_flow, flow_roots(current["user"], project), scope, name, user=current["user"] or ""
    )
    dcc_nodes.reset_cache()
    return got
