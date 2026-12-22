"""Team calendar routes (2026-09-30): commitments and proposals.

A proposal to someone else pings them (their @mentions, same badge as the chat);
their answer (accept / postpone / decline) pings the author back.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from typing import Any

from core import config
from fastapi import APIRouter, HTTPException
from features.accounts.api import same_user
from features.activity import api as activity_api
from features.calendar import api as calendar
from flux_runtime.logs import get_logger
from pydantic import BaseModel
from utils import project_utils

log = get_logger(__name__)
router = APIRouter()


def _ensure_project(project: str) -> None:
    if not project_utils.project_exists(project):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")


def _user() -> str:
    return config.get_current_user() or "unknown"


def _ping(
    project: str, from_user: str, to_user: str, text: str, detail: str = "", span: str = "", title: str = ""
) -> None:
    """Best-effort @mention so the person sees it in their mentions (never fails a save).
    *detail* (proposal | accept | postpone | decline), *span* and *title* make the phone
    notification (the title only when the project allows it)."""
    try:
        activity_api.record_mentions(
            from_user,
            f"cal_{uuid.uuid4().hex[:8]}",
            f"@{to_user} {text}",
            project=project,
            notify_kind="calendar",
            notify_detail=detail,
            notify_entity=span,
            notify_text=title,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Calendar ping to %s failed: %s", to_user, exc)


def _span(item: dict[str, Any]) -> str:
    return item["start"] if item["start"] == item["end"] else f"{item['start']} > {item['end']}"


async def _mutate(project: str, fn: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
    """Load, apply *fn(data)* and save in the executor; maps store errors to HTTP."""
    _ensure_project(project)
    loop = asyncio.get_running_loop()

    def _do() -> dict[str, Any]:
        data = calendar.load_calendar(project)
        result = fn(data)
        calendar.save_calendar(project, data)
        return result

    try:
        return await loop.run_in_executor(None, _do)
    except calendar.CalendarForbidden as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except calendar.CalendarError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        log.exception("calendar update failed")
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/{project}/publishes")
async def get_publishes(project: str, start: str, end: str) -> dict[str, Any]:
    """Publishes of the project between two dates (activity log, archives included)."""
    _ensure_project(project)
    loop = asyncio.get_running_loop()
    try:
        items = await loop.run_in_executor(None, lambda: calendar.publishes_between(project, start, end))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"publishes": items}


@router.get("/{project}")
async def get_calendar(project: str) -> dict[str, Any]:
    _ensure_project(project)
    loop = asyncio.get_running_loop()
    data = await loop.run_in_executor(None, lambda: calendar.load_calendar(project))
    return {"items": calendar.resolve_calendar_items(data["items"]), "me": _user()}


class CreateRequest(BaseModel):
    title: str
    owner: str = ""  # empty = me; someone else = a proposal that pings them
    start: str
    end: str = ""
    note: str = ""
    link: str = ""


@router.post("/{project}/items")
async def create_item(project: str, req: CreateRequest) -> dict[str, Any]:
    by = _user()
    item = await _mutate(
        project,
        lambda d: calendar.create_item(
            d, by, req.title, req.owner or by, req.start, req.end or None, req.note, req.link
        ),
    )
    if item["status"] == "proposed":
        _ping(
            project,
            by,
            item["owner"],
            f"te propose : {item['title']} ({_span(item)}), a valider dans le Calendrier",
            "proposal",
            _span(item),
            item["title"],
        )
    return {"item": item}


class RespondRequest(BaseModel):
    action: str  # accept | postpone | decline
    start: str = ""
    end: str = ""


@router.post("/{project}/items/{item_id}/respond")
async def respond(project: str, item_id: str, req: RespondRequest) -> dict[str, Any]:
    by = _user()
    item = await _mutate(
        project, lambda d: calendar.respond_to_proposal(d, item_id, by, req.action, req.start or None, req.end or None)
    )
    words = {"accept": "a accepte", "postpone": "a decale puis accepte", "decline": "a refuse"}
    if item.get("created_by") and not same_user(item["created_by"], by):
        _ping(
            project,
            by,
            item["created_by"],
            f"{words.get(req.action, req.action)} : {item['title']} ({_span(item)})",
            req.action,
            _span(item),
            item["title"],
        )
    return {"item": item}


class UpdateRequest(BaseModel):
    title: str | None = None
    note: str | None = None
    link: str | None = None
    start: str | None = None
    end: str | None = None
    status: str | None = None  # accepted (not started) | in_progress | done


@router.patch("/{project}/items/{item_id}")
async def update_item(project: str, item_id: str, req: UpdateRequest) -> dict[str, Any]:
    by = _user()
    item = await _mutate(project, lambda d: calendar.update_item(d, item_id, by, **req.model_dump()))
    return {"item": item}


@router.delete("/{project}/items/{item_id}")
async def delete_item(project: str, item_id: str) -> dict[str, Any]:
    by = _user()
    item = await _mutate(project, lambda d: calendar.delete_item(d, item_id, by))
    return {"ok": True, "id": item["id"]}
