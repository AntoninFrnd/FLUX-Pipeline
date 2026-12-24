"""Activity feed, personal notifications, team chat and @mentions."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from typing import Any

from core import config
from core.paths import (
    get_activity_path,
    get_activity_read_path,
    get_mentions_path,
    get_mentions_read_path,
    get_users_dir,
)
from core.repository_factory import get_repository
from fastapi import APIRouter, HTTPException, Request, Response
from features.activity.api import (
    ARCHIVE_STEM_ACTIVITY,
    ARCHIVE_STEM_MENTIONS,
    assignments,
    delete_message,
    edit_message,
    followed_shots,
    get_events_and_unread,
    get_mentions_and_unread,
    get_messages,
    get_user_list,
    mark_all_as_read,
    mark_mentions_read,
    personal_feed,
    read_archive_events,
    resolve_chat_path,
    send_message,
)
from flux_runtime.json_files import file_validator, stat_sig
from flux_runtime.logs import get_logger
from pydantic import BaseModel, Field
from utils import user_utils

log = get_logger(__name__)
router = APIRouter()


# ── Conditional GET: an unchanged ETag answers 304 ────────────────────


def _etag(validator: str, view: str) -> str:
    """Weak ETag from a file *validator* (stat token) + a per-*view* key.

    The validator reflects the source file; *view* folds in the query params
    (limit/user/…) so two differently-filtered views of the same file never
    collide, while an unchanged file+view still short-circuits to 304.
    """
    digest = hashlib.sha1(f"{validator}|{view}".encode()).hexdigest()[:16]
    return f'W/"{digest}"'


def _strip_weak(tag: str) -> str:
    tag = tag.strip()
    if tag.startswith(("W/", "w/")):
        tag = tag[2:]
    return tag.strip()


def not_modified(request: Request, etag: str) -> bool:
    """True if the request's If-None-Match matches *etag* (weak comparison)."""
    inm = request.headers.get("if-none-match")
    if not inm:
        return False
    if inm.strip() == "*":
        return True
    target = _strip_weak(etag)
    return target in [_strip_weak(tag) for tag in inm.split(",")]


class ChatAttachment(BaseModel):
    name: str = Field(max_length=200)
    file: str = Field(pattern=r"^[0-9a-f]{20}\.[a-z0-9]{1,8}$")  # copied by POST /team/{project}/files
    size: int = Field(ge=0)
    image: bool = False


class ChatMessage(BaseModel):
    user: str | None = None
    message: str
    project: str
    # Team page: all optional, the home chat sends none of them.
    channel: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")
    reply_to: str | None = Field(default=None, max_length=80)
    attachments: list[ChatAttachment] = Field(default_factory=list[ChatAttachment], max_length=10)
    notify_all: bool = False


class MentionsReadRequest(BaseModel):
    user: str | None = None


@router.get("", response_model=dict[str, Any])
async def get_activity(
    request: Request,
    response: Response,
    limit: int = 50,
    user: str | None = None,
    action: str | None = None,
    project: str | None = None,
) -> dict[str, Any] | Response:
    """Return activity events with optional filters.

    Returns empty results (not 500) when FLUX_ROOT is not yet set (first-launch state).

    Conditional GET: an ETag derived from the file's stat + the query params lets
    an unchanged poll short-circuit to 304 without reading or serialising the
    file. The unread count depends only on file content, so it is covered too.
    """
    try:
        path = get_activity_path()
    except RuntimeError:
        return {"events": [], "unread_count": 0}

    sig = stat_sig(path)
    # ETag validators come from the repository, not a raw file stat: under the
    # SQLite backend the log and the read-status live in the base, not on disk, so
    # activite.json's mtime is frozen while the data changes — a stat-based ETag
    # would then 304 forever (mark-read looked dead, new events never surfaced).
    # version_token tracks the data on every backend (== the old stat token for
    # JSON). Read-status is folded in so marking-read invalidates the cached 304
    # even though the event log itself is unchanged.
    repo = get_repository()
    log_tok = repo.version_token("activity_log", str(path))
    read_tok = repo.version_token("read_state", str(get_activity_read_path()))
    # "0" == nothing stored yet → no ETag, always fetch (matches the pre-frontier
    # "missing file → no validator" behaviour, now backend-agnostic).
    etag = _etag(log_tok, f"a:{limit}:{user}:{action}:{project}:{read_tok}") if log_tok != "0" else None
    if etag and not_modified(request, etag):
        return Response(status_code=304, headers={"ETag": etag})

    loop = asyncio.get_running_loop()
    events, unread = await loop.run_in_executor(
        None,
        lambda: get_events_and_unread(
            limit=limit,
            user=user,
            action=action,
            project=project,
            path=path,
            sig=sig,
        ),
    )
    if etag:
        response.headers["ETag"] = etag
    return {"events": events, "unread_count": unread}


@router.get("/notifications")
async def get_notifications(project: str, scope: str = "self", limit: int = 200) -> dict[str, Any]:
    """Activity of ONE project for the CURRENT artist.

    scope "self": only events of shots they follow, favorite tasks and tasks assigned
    to them; "global": every event of the project. Each event carries ``reason``
    (None when it does not concern the artist). The artist is the backend's current
    user, never a query parameter, so one artist cannot read another's selection.
    """
    if scope not in ("self", "global"):
        raise HTTPException(status_code=400, detail="scope must be 'self' or 'global'")
    user = config.get_current_user() or ""
    try:
        path = get_activity_path()
    except RuntimeError:
        return {"events": [], "followed_shots": [], "user": user}

    from features.production.api import load_production  # noqa: PLC0415 - loaded on use

    def _build() -> dict[str, Any]:
        events, _ = get_events_and_unread(limit=5000, project=project, path=path)
        favorites: list[str] = []
        if user:
            production_prefs: dict[str, Any] = user_utils.read_user_data(user).get("production") or {}
            stored: list[Any] = production_prefs.get("favorites") or []
            favorites = [favorite for favorite in stored if isinstance(favorite, str)]
        try:
            production = load_production(project)
        except Exception:  # noqa: BLE001 - a project without production still has activity
            production = {}
        sequence_names: dict[Any, str] = {}
        for sequence in production.get("sequences", []):
            sequence_names[sequence.get("id")] = str(sequence.get("name", ""))
        existing: set[tuple[str, str]] = set()
        for shot in production.get("shots", []):
            existing.add((sequence_names.get(shot.get("seq_id"), ""), str(shot.get("name", ""))))

        feed = personal_feed(
            events, project=project, scope=scope, favorites=favorites, assigned=assignments(production, user)
        )
        followed = [
            {"seq": seq, "shot": shot, "exists": (seq, shot) in existing}
            for seq, shot in followed_shots(favorites, project)
        ]
        return {"events": feed[: max(1, min(limit, 1000))], "user": user, "followed_shots": followed}

    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _build)


@router.get("/history")
async def get_activity_history(limit: int = 200, offset: int = 0, kind: str = "activity") -> dict[str, Any]:
    """Return older, rotated events from the cold archives — on demand only.

    This never runs on the polling path; the Activity page calls it when the
    user asks to load history beyond the bounded hot file. *kind* selects the
    feed ("activity" or "mentions").
    """
    stem = ARCHIVE_STEM_MENTIONS if kind == "mentions" else ARCHIVE_STEM_ACTIVITY
    loop = asyncio.get_running_loop()
    try:
        events, has_more = await loop.run_in_executor(
            None,
            lambda: read_archive_events(stem, limit, offset),
        )
    except RuntimeError:
        return {"events": [], "has_more": False}
    return {"events": events, "has_more": has_more}


@router.post("/read-all")
async def mark_all_read() -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, mark_all_as_read)
    return {"success": True}


@router.get("/chat", response_model=dict[str, Any])
async def get_chat(
    request: Request,
    response: Response,
    limit: int = 100,
    project: str | None = None,
) -> dict[str, Any] | Response:
    """Return the last *limit* messages of *project*'s team chat.

    Each project has its own chat (DOSSIER_PROJETS/<project>/teamChat.json).
    Returns empty messages (not 500) when FLUX_ROOT is not yet set, no project is
    given or the project does not exist; the user list is still returned.

    Conditional GET: the ETag reflects teamChat.json *and* the user_spec directory's
    stat — the latter because the response also carries the @-autocomplete user
    list, so adding/removing a user must invalidate the cached view too.
    """
    try:
        users_validator = file_validator(get_users_dir())
    except RuntimeError:
        return {"messages": [], "users": []}
    try:
        chat_path = resolve_chat_path(project)
    except (ValueError, FileNotFoundError, RuntimeError):
        loop = asyncio.get_running_loop()
        return {"messages": [], "users": await loop.run_in_executor(None, get_user_list)}

    # Chat log validator via the repository (SQLite-safe: teamChat.json's mtime is
    # frozen under the DB backend, so a raw file stat would 304 forever and new
    # messages would never appear). The user_spec dir stat stays a real filesystem
    # validator — the @-autocomplete list is folders on disk, not a repo doc.
    validator = get_repository().version_token("chat_log", str(chat_path))
    # Channels the artist does not see (Team, access per channel): their state is part of the view.
    from features.team import api as team  # noqa: PLC0415 - loaded on use
    from flux_flows.services import page_data  # noqa: PLC0415 - loaded on use

    me = config.get_current_user() or ""
    chat_project = project or ""  # never empty here, its chat was found
    try:
        meta_tag = page_data.etag(team.team_folder(chat_project))
    except (OSError, RuntimeError, ValueError):
        meta_tag = ""
    etag = _etag(validator, f"c:{project}:{limit}:{users_validator}:{me}:{meta_tag}") if validator != "0" else None
    if etag and not_modified(request, etag):
        return Response(status_code=304, headers={"ETag": etag})

    loop = asyncio.get_running_loop()
    # get_messages caches internally (burst window); the stat above is the ETag's.
    messages = await loop.run_in_executor(None, lambda: get_messages(limit=limit, path=chat_path))
    hidden = await loop.run_in_executor(None, lambda: team.hidden_channels(chat_project, me))
    if hidden:
        messages = [m for m in messages if m.get("channel") not in hidden]
    users = await loop.run_in_executor(None, get_user_list)
    if etag:
        response.headers["ETag"] = etag
    return {"messages": messages, "users": users}


@router.post("/chat")
async def post_chat(req: ChatMessage) -> dict[str, Any]:
    """Send a message to *project*'s team chat (records @mentions for notified users)."""
    user = req.user or config.get_current_user() or "unknown"
    _check_chat_project(req.project)
    loop = asyncio.get_running_loop()
    audience: Callable[[str], bool] | None = None
    quiet: Callable[[str], bool] | None = None

    if req.notify_all:
        # Muted channel / group: no phone for that artist, an @mention still rings.
        from features.team import api as team  # noqa: PLC0415 - loaded on use

        all_records = await loop.run_in_executor(None, lambda: team.read_team(req.project)["records"])

        def is_muted(who: str) -> bool:
            return team.is_muted(who, req.project, req.channel, all_records)

        quiet = is_muted

    if req.channel:
        # A restricted channel: only the artists who see it may post, be @mentioned or notified.
        from features.team import api as team  # noqa: PLC0415 - loaded on use

        records = await loop.run_in_executor(None, lambda: team.read_team(req.project)["records"])
        hidden = await loop.run_in_executor(None, lambda: team.hidden_channels(req.project, user, records))
        if req.channel in hidden:
            raise HTTPException(status_code=403, detail=f"Tu ne vois pas le canal #{req.channel}")
        # Read only / announcement channel: leads and supervisors post, the others read and react.
        from features.roles import api as roles_api  # noqa: PLC0415 - loaded on use

        read_only = team.is_read_only(team.channel_record(records, req.channel))
        if read_only and not await loop.run_in_executor(
            None, lambda: roles_api.can(req.project, "team_channels", user=user)
        ):
            raise HTTPException(
                status_code=403, detail=f"#{req.channel} est en lecture seule : seuls les leads y ecrivent"
            )
        channel = req.channel

        def sees_channel(who: str) -> bool:
            return channel not in team.hidden_channels(req.project, who, records)

        audience = sees_channel

    ok = await loop.run_in_executor(
        None,
        lambda: send_message(
            user,
            req.message,
            project=req.project,
            channel=req.channel,
            reply_to=req.reply_to,
            attachments=[a.model_dump() for a in req.attachments],
            notify_all=req.notify_all,
            audience=audience,
            quiet=quiet,
        ),
    )
    if not ok:
        raise HTTPException(status_code=500, detail="Impossible d'envoyer le message")
    return {"success": True}


class ChatEdit(BaseModel):
    project: str
    message: str = Field(max_length=4000)


def _check_chat_project(project: str) -> None:
    try:
        resolve_chat_path(project)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Nom de projet invalide") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail="Workspace FLUX non configure") from exc


@router.patch("/chat/{msg_id}")
async def patch_chat(msg_id: str, req: ChatEdit) -> dict[str, Any]:
    """Edit one's own message (an appended record; the Discord bridge forwards it)."""
    _check_chat_project(req.project)
    user = config.get_current_user() or "unknown"
    try:
        await asyncio.to_thread(edit_message, user, msg_id, req.message, req.project)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Message introuvable (supprime ?)") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"success": True}


@router.delete("/chat/{msg_id}")
async def delete_chat(msg_id: str, project: str) -> dict[str, Any]:
    """Delete one's own message, or any message for a lead / supervisor of the project."""
    _check_chat_project(project)
    user = config.get_current_user() or "unknown"

    from features.roles import api as roles_api  # noqa: PLC0415 - loaded on use

    def work() -> None:
        delete_message(user, msg_id, project, is_lead=roles_api.can(project, "team_channels", user=user))

    try:
        await asyncio.to_thread(work)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Message introuvable (deja supprime ?)") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"success": True}


@router.get("/chat/mentions", response_model=dict[str, Any])
async def get_chat_mentions(
    request: Request,
    response: Response,
    user: str | None = None,
    unread_only: bool = False,
) -> dict[str, Any] | Response:
    """Return @mentions addressed to *user* (defaults to the current user).

    Conditional GET: ETag from chatMentions.json's stat + the (user, unread_only)
    view. The unread count is over the whole file for *user*, so it is covered by
    the file validator regardless of unread_only.
    """
    who = user or config.get_current_user() or "unknown"
    try:
        path = get_mentions_path()
    except RuntimeError:
        return {"mentions": [], "unread_count": 0}

    sig = stat_sig(path)
    # Repository-derived validators (SQLite-safe, like /activity above): the log
    # token + the read-status token, so a mark-read invalidates the cached 304.
    repo = get_repository()
    log_tok = repo.version_token("mentions_log", str(path))
    read_tok = repo.version_token("read_state", str(get_mentions_read_path()))
    etag = _etag(log_tok, f"m:{who}:{unread_only}:{read_tok}") if log_tok != "0" else None
    if etag and not_modified(request, etag):
        return Response(status_code=304, headers={"ETag": etag})

    loop = asyncio.get_running_loop()
    mentions, unread = await loop.run_in_executor(
        None,
        lambda: get_mentions_and_unread(who, unread_only, path=path, sig=sig),
    )
    if etag:
        response.headers["ETag"] = etag
    return {"mentions": mentions, "unread_count": unread}


@router.post("/chat/mentions/read")
async def read_chat_mentions(req: MentionsReadRequest) -> dict[str, Any]:
    """Mark every mention addressed to the current user as read."""
    who = req.user or config.get_current_user() or "unknown"
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, lambda: mark_mentions_read(who))
    return {"success": True}
