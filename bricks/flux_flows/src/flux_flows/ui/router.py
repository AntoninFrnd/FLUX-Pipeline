"""The Flows routes, mounted on /flows by the FLUX backend or served alone by `serve`.

What only the pipe knows (roles, Team chat) comes from the ports; without a host every route answers 503.
Reads are open to everyone, every change checks the rights of the local user first: a guard, not security.
The scope and the project come from the query or the body. The fixed paths are included before `/{name}`,
so that a flow never hides them (their names are reserved in `core.model`).
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends

from flux_flows.infrastructure import store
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
    """Every flow of every available scope, with its Ouvrir category."""
    current = await asyncio.to_thread(rights.current_rights)
    entries = await call_or_http_error(store.list_flows, flow_roots(current["user"], project))
    return [{**e, "category": flow_category(e["scope"], e["name"])} for e in entries]


FIXED_PATHS = (catalog, history, pages, page_content, team_chat, bridges)
FLOW_PATHS = (versions, activation, library, launch)
for routes in (*FIXED_PATHS, *FLOW_PATHS):
    router.include_router(routes.router)
