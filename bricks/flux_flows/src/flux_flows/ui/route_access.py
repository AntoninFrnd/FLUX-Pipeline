"""What every Flows route shares: the rights, the folders of a scope, the store errors turned into HTTP answers."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any, ParamSpec, TypeVar, cast

from fastapi import HTTPException
from fastapi.requests import HTTPConnection
from flux_runtime.logs import get_logger
from pydantic import BaseModel

from flux_flows.core import pages
from flux_flows.core.model import Flow, FlowSchemaError, parse_flow
from flux_flows.core.ports import PortsNotPluggedError, plugged_ports
from flux_flows.infrastructure import locations, store
from flux_flows.infrastructure.store import FlowStoreError
from flux_flows.services import (
    check_net,
    page_inputs,
    page_links,
    rights,
    validate,
)

log = get_logger("flows.router")

Roots = dict[str, Path | None]
Params = ParamSpec("Params")
Result = TypeVar("Result")


async def require_host(connection: HTTPConnection) -> None:
    """503 while no host plugged its ports: almost every route needs a folder or a right."""
    if connection.scope["type"] == "websocket":
        return  # the run messages need no port, and a refused handshake has no body to say why
    try:
        plugged_ports()
    except PortsNotPluggedError as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc)}) from exc


def http_error(exc: FlowStoreError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"message": str(exc), **exc.detail})


async def require_right(action: str, scope: str) -> dict[str, Any]:
    """Rights of the local user, 403 without the box (a guard, not security)."""
    current = await asyncio.to_thread(rights.current_rights)
    try:
        rights.check(current, action, scope)
    except ValueError as exc:  # FlowRightsError, or an unknown scope
        if isinstance(exc, FlowStoreError):
            raise http_error(exc) from exc
        raise HTTPException(status_code=400, detail={"message": str(exc)}) from exc
    return current


def validation_env(roots: Roots, scope: str, name: str, project: str | None) -> check_net.Env:
    """Env of a flow of *scope*: its project, FlowCall loader, dry-run result, shipped copy."""

    def loader(other: str) -> Flow | None:
        found = store.resolve(roots, other)
        return store.read_flow(roots, found, other)["flow"] if found else None

    def page_lookup(page_id: str) -> pages.Page | None:
        return page_inputs.load_page(page_id, project)

    state: dict[str, Any] = {}
    root = roots.get(scope)
    if root is not None and scope != "shipped":
        state = store.read_state(Path(root), name)
    done = cast("dict[str, Any]", state.get("dry_run_ok") or {})
    tested = done.get("nodes_simulated") if done.get("version") == state.get("current") else None
    return check_net.default_env(
        project if scope == "project" else None,
        flow_loader=loader,
        tested=tested,
        shipped_changed=store.shipped_changed(roots, scope, name),
        page_links=_links_to(name, project),
        page_lookup=page_lookup,
    )


def _links_to(name: str, project: str | None) -> list[dict[str, Any]]:
    """Links of the TOOL pages to the flow *name* (W_PAGE_LINK_BROKEN, P7)."""
    try:
        return [link for link in page_links.all_links(locations.page_roots(project)) if link["flow"] == name]
    except (ValueError, OSError):
        return []


def flow_issues(roots: Roots, scope: str, flow: Flow, project: str | None) -> list[check_net.Issue]:
    return validate.validate(flow, validation_env(roots, scope, flow.name, project))


def issue_dicts(issues: list[check_net.Issue]) -> list[dict[str, Any]]:
    return [i.to_dict() for i in issues]


def page_roots(project: str | None) -> Roots:
    try:
        return locations.page_roots(project)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc)}) from exc


def flow_roots(user: str | None, project: str | None) -> Roots:
    try:
        return locations.roots_for(user=user, project=project)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc)}) from exc


def flow_category(scope: str, name: str = "") -> str:
    # Ouvrir lists Pipe (shipped + team), Projet, Perso (TDs); the
    # shipped example_* flows have their own Exemples category (read only, duplicated to be used).
    if scope == "shipped" and name.startswith(store.EXAMPLE_PREFIX):
        return "examples"
    return {"shipped": "pipe", "team": "pipe", "project": "project", "perso": "perso"}[scope]


async def call_or_http_error(fn: Callable[Params, Result], *args: Params.args, **kwargs: Params.kwargs) -> Result:
    try:
        return await asyncio.to_thread(fn, *args, **kwargs)
    except FlowStoreError as exc:
        raise http_error(exc) from exc
    except FlowSchemaError as exc:
        raise HTTPException(status_code=422, detail={"message": str(exc)}) from exc
    except OSError as exc:  # a file another program holds: nothing was changed, the user can try again
        raise HTTPException(status_code=503, detail={"message": f"fichier inaccessible : {exc}"}) from exc


def parse_flow_body(doc: dict[str, Any], name: str) -> Flow:
    try:
        flow = parse_flow(doc)
    except FlowSchemaError as exc:
        raise HTTPException(status_code=422, detail={"message": str(exc)}) from exc
    if flow.name != name:
        raise HTTPException(status_code=400, detail={"message": "le nom du flow ne correspond pas a l'adresse"})
    return flow


class ScopeBody(BaseModel):
    scope: str
    project: str | None = None
