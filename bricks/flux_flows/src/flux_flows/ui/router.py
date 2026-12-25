"""The Flows routes, mounted on /flows by the FLUX backend or served alone by `serve`.

What only the pipe knows (roles, Team chat) comes from the ports; without a host every route answers 503.
Reads are open to everyone, every change checks the rights of the local user first: a guard, not security.
The scope and the project come from the query or the body. The fixed paths are included before `/{name}`,
so that a flow never hides them (their names are reserved in `core.model`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Set as AbstractSet
from typing import Any

from fastapi import APIRouter, Depends

from flux_flows.core.ports import ProjectSetupError, plugged_ports
from flux_flows.infrastructure import store
from flux_flows.nodes import registry
from flux_flows.services import rights
from flux_flows.ui.route_access import call_or_http_error, flow_category, flow_roots, require_host
from flux_flows.ui.routes import (
    activation,
    bridges,
    catalog,
    history,
    launch,
    library,
    page_content,
    pages,
    team_chat,
    versions,
)

router = APIRouter(dependencies=[Depends(require_host)])


@router.get("")
async def list_flows(project: str | None = None) -> list[dict[str, Any]]:
    """Every flow of every available scope, with its Ouvrir category. A shipped flow is left out when it cannot run
    here: one of its nodes is not installed, or belongs to a brick the project does not use."""
    current = await asyncio.to_thread(rights.current_rights)
    entries = await call_or_http_error(store.list_flows, flow_roots(current["user"], project))
    inactive = await asyncio.to_thread(_inactive_bricks, project)

    listed: list[dict[str, Any]] = []
    for entry in entries:
        node_types = entry.pop("node_types")
        if entry["scope"] == "shipped" and not registry.can_run_all(node_types, inactive):
            continue
        listed.append({**entry, "category": flow_category(entry["scope"], entry["name"])})
    return listed


def _inactive_bricks(project: str | None) -> AbstractSet[str]:
    if not project:
        return frozenset()
    try:
        return plugged_ports().settings.inactive_bricks(project)
    except ProjectSetupError:  # said by the catalogue and by every check: the list itself stays readable
        return frozenset()


FIXED_PATHS = (catalog, history, pages, page_content, team_chat, bridges)
FLOW_PATHS = (versions, activation, library, launch)
for routes in (*FIXED_PATHS, *FLOW_PATHS):
    router.include_router(routes.router)
