"""Routes of what a page stores: its collections, their media, its history, the board templates."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel

from flux_flows.core import pages
from flux_flows.infrastructure import events, page_store
from flux_flows.services import (
    board_mentions,
    board_templates,
    page_data,
    rights,
)
from flux_flows.ui.route_access import call_or_http_error, page_roots

router = APIRouter()


def _page_and_spec(page_id: str, collection: str, project: str | None) -> tuple[Path, pages.DataSpec]:
    page_roots(project)  # 400 on a bad project name
    folder, spec, _ = page_data.locate(page_id, collection, project)
    return folder, spec


# The description is a string, not a docstring: the API text keeps its decision number.
@router.get(
    "/board_templates",
    description="Board templates shipped with FLUX (ADR 0074): objects with local keys, inserted like a paste.",
)
async def get_board_templates() -> dict[str, Any]:
    return {"templates": await asyncio.to_thread(board_templates.list_templates)}


@router.get("/pages/{page_id}/data/{collection}")
async def get_page_data(
    page_id: str, collection: str, project: str | None = None, etag: str | None = None
) -> dict[str, Any]:
    """Records of a collection; with the etag the reader has: {unchanged: true} when nothing moved."""

    def work() -> dict[str, Any]:
        folder, spec = _page_and_spec(page_id, collection, project)
        extra = {"schema": pages.BOARD_SCHEMA} if spec.kind == "board" else {}
        return {**page_data.read_records(folder, etag), "write": spec.write, **extra}

    return await call_or_http_error(work)


class PageDataBody(BaseModel):
    project: str | None = None
    ops: list[dict[str, Any]]


@router.post("/pages/{page_id}/data/{collection}")
async def post_page_data(page_id: str, collection: str, body: PageDataBody) -> dict[str, Any]:
    """put / del operations, appended to the journal of the local user (everyone, or Team TD
    when the collection says write: team_td)."""
    current = await asyncio.to_thread(rights.current_rights)

    def work() -> dict[str, Any]:
        folder, spec = _page_and_spec(page_id, collection, body.project)
        if not page_data.can_write(spec, current):
            raise rights.FlowRightsError("team_td")
        result = page_data.write_ops(folder, spec, body.ops, user=current["user"] or "")
        if spec.kind == "board":  # @name in a new comment -> phone notification
            board_mentions.notify_comments(body.ops, current["user"] or "", body.project, page_id)
        return result

    done = await call_or_http_error(work)
    events.emit(
        {
            "type": "page_data",
            "page": page_id,
            "collection": collection,
            "project": body.project,
            "etag": done["etag"],
            "by": current["user"],
        }
    )
    return done


class PageMediaBody(BaseModel):
    project: str | None = None
    path: str  # a local file the user picked (copied, never uploaded)


@router.post("/pages/{page_id}/data/{collection}/media")
async def post_page_media(page_id: str, collection: str, body: PageMediaBody) -> dict[str, Any]:
    current = await asyncio.to_thread(rights.current_rights)

    def work() -> dict[str, Any]:
        folder, spec = _page_and_spec(page_id, collection, body.project)
        if not page_data.can_write(spec, current):
            raise rights.FlowRightsError("team_td")
        return {"image": page_data.add_image(folder, body.path)}

    return await call_or_http_error(work)


@router.get("/pages/{page_id}/data/{collection}/media/{name}")
async def get_page_media(page_id: str, collection: str, name: str, project: str | None = None) -> FileResponse:
    """An image of a collection, for <img src> (display only, like production/ref)."""

    def work() -> Path:
        folder, _ = _page_and_spec(page_id, collection, project)
        return page_data.media_file(folder, name)

    path = await call_or_http_error(work)
    return FileResponse(path, media_type=page_data.media_type(name))


@router.get("/pages/{page_id}/history")
async def get_page_history(page_id: str, scope: str, project: str | None = None) -> list[dict[str, Any]]:
    return await call_or_http_error(page_store.list_history, page_roots(project), scope, page_id)
