"""Routes of the chat TOOL widget (ADR 0077, 0091), around the team chat of routers/activity.py:
GET  /team/{project}/meta            channels, reactions, pins (per author journals, etag)
POST /team/{project}/meta            put / del ops (channels and pins: leads; a reaction: its author)
POST /team/{project}/files           copy a local file to attach it to a message (ADR 0005)
GET  /team/{project}/files/{name}    show / download an attachment
GET  /team/{project}/mutes           this artist's muted channels / groups; PUT: replace them (P5)
"""

from __future__ import annotations

import asyncio
from typing import Any

from core import config
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from features.team import api as team
from flux_flows.infrastructure.store import FlowStoreError
from pydantic import BaseModel, Field

router = APIRouter()


def _project_ok(project: str) -> None:
    # Imported here: the router import stays as light as before.
    from features.activity import api as activity_api  # noqa: PLC0415

    try:
        activity_api.resolve_chat_path(project)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Nom de projet invalide") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail="Workspace FLUX non configure") from exc


def _store_error(exc: FlowStoreError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


@router.get("/{project}/meta")
async def get_meta(project: str, etag: str | None = None) -> dict[str, Any]:
    _project_ok(project)
    # Imported here: the router import stays as light as before.
    from features.roles import api as roles_api  # noqa: PLC0415

    result = await asyncio.to_thread(team.read_team, project, etag)
    lead = await asyncio.to_thread(roles_api.can, project, "team_channels")
    if result.get("records") is not None and not lead:
        # Channels this artist does not see are left out (their messages too, GET /activity/chat).
        user = config.get_current_user() or ""
        hidden = await asyncio.to_thread(team.hidden_channels, project, user, result["records"])
        if hidden:
            seen: list[dict[str, Any]] = []
            for record in result["records"]:
                if record.get("kind") != "channel" or record.get("name") not in hidden:
                    seen.append(record)
            result = {**result, "records": seen}
    return {**result, "lead": lead, "files_dir": str(team.files_dir(project))}


class MutesBody(BaseModel):
    channels: list[str] = Field(default_factory=list, max_length=team.MAX_MUTED)
    groups: list[str] = Field(default_factory=list, max_length=team.MAX_MUTED)


@router.get("/{project}/mutes")
async def get_mutes(project: str) -> dict[str, Any]:
    _project_ok(project)
    return await asyncio.to_thread(team.read_mutes_of, config.get_current_user() or "", project)


@router.put("/{project}/mutes")
async def put_mutes(project: str, body: MutesBody) -> dict[str, Any]:
    _project_ok(project)
    try:
        return await asyncio.to_thread(
            team.write_mutes_of, config.get_current_user() or "", project, body.channels, body.groups
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


class MetaBody(BaseModel):
    ops: list[dict[str, Any]]


@router.post("/{project}/meta")
async def post_meta(project: str, body: MetaBody) -> dict[str, Any]:
    _project_ok(project)
    # Imported here: the router import stays as light as before.
    from features.roles import api as roles_api  # noqa: PLC0415

    user = config.get_current_user() or ""

    def work() -> dict[str, Any]:
        return team.write_team(project, body.ops, user=user, is_lead=roles_api.can(project, "team_channels"))

    try:
        return await asyncio.to_thread(work)
    except FlowStoreError as exc:
        raise _store_error(exc) from exc


class AttachBody(BaseModel):
    path: str  # a local file the artist picked or dropped (copied, never uploaded)


@router.post("/{project}/files")
async def post_file(project: str, body: AttachBody) -> dict[str, Any]:
    _project_ok(project)
    try:
        return await asyncio.to_thread(team.attach_file, project, body.path)
    except FlowStoreError as exc:
        raise _store_error(exc) from exc


@router.get("/{project}/files/{name}")
async def get_file(project: str, name: str) -> FileResponse:
    _project_ok(project)
    try:
        path = await asyncio.to_thread(team.attached_file_path, project, name)
    except FlowStoreError as exc:
        raise _store_error(exc) from exc
    return FileResponse(path)
