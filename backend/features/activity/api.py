"""Public door of activity: the only module other code imports from features.activity.

The engine is the flux_activity brick (bricks/flux_activity): journal, team chat, @mentions, personal
notifications (ADR 0045). This door plugs into it what only the FLUX backend knows: the metadata repository
(JSON or SQLite), the FLUX paths, the account aliases (an artist may be renamed), the user folders and the
core.events bus (event_wiring: Flows event.on_publish, phone notifications).

The services are built at each call, from core.paths and the repository of that moment, so a test that
patches them (or get_user_list here) is followed. The function names are the ones callers used before the
brick existed.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from core import events, paths
from core.repository_factory import get_repository
from flux_activity import (
    ARCHIVE_STEM_ACTIVITY,
    ARCHIVE_STEM_MENTIONS,
    Assignments,
    Audience,
    Entry,
    Feeds,
    FeedStore,
    Journal,
    Mentions,
    StatSignature,
    TeamChat,
    followed_shots,
    mention_targets,
    parse_pings,
    publish_entity,
)
from flux_activity import assignments as assignments_of
from flux_activity import personal_feed as personal_feed_of
from flux_activity import reason_for as reason_of
from flux_naming.naming import parse_published_filename

from features.accounts.api import load_aliases, resolve_user, same_user

__all__ = [
    "ARCHIVE_STEM_ACTIVITY",
    "ARCHIVE_STEM_MENTIONS",
    "Journal",
    "assignments",
    "delete_message",
    "edit_message",
    "followed_shots",
    "get_all_events",
    "get_events_and_unread",
    "get_mentions",
    "get_mentions_and_unread",
    "get_messages",
    "get_user_list",
    "log_event",
    "log_publish",
    "mark_all_as_read",
    "mark_as_read",
    "mark_mentions_read",
    "mentioned_artists",
    "parse_pings",
    "personal_feed",
    "post_message",
    "publish_entity",
    "read_archive_events",
    "reason_for",
    "record_mentions",
    "resolve_chat_path",
    "send_message",
]


class FluxFiles:
    """The feeds of the FLUX root, through core.paths (RuntimeError before the first-launch setup)."""

    def flux_root(self) -> Path | None:
        """The FLUX root portable paths are written against."""
        return paths.get_flux_root()

    def activity_log(self) -> Path:
        """config/activite.json."""
        return paths.get_activity_path()

    def mentions_log(self) -> Path:
        """config/chatMentions.json."""
        return paths.get_mentions_path()

    def project_chat(self, project: str) -> Path:
        """The teamChat.json of the project (setup folder, or legacy root)."""
        return paths.get_project_chat_path(project)

    def archive_dir(self) -> Path:
        """config/archive."""
        return paths.get_archive_dir()

    def archive_file(self, stem: str, month: str) -> Path:
        """config/archive/<stem>_<YYYYMM>.json."""
        return paths.get_archive_path(stem, month)


class AccountNames:
    """Artist names through the rename table of accounts, read once per door call."""

    def __init__(self, aliases: dict[str, str] | None = None) -> None:
        self._aliases = load_aliases() if aliases is None else aliases

    def current(self, name: str) -> str:
        """The current name of *name*."""
        return str(resolve_user(name, self._aliases))

    def same(self, first: object, second: object) -> bool:
        """True when both are the same artist."""
        return same_user(first, second, self._aliases)

    def renamed(self) -> Mapping[str, str]:
        """{OLD: CURRENT} of every renamed artist."""
        return self._aliases


# ── journal ──────────────────────────────────────────────────────────────────


def log_event(
    user: str,
    action: str,
    project: str,
    filename: str | None = None,
    path: Path | None = None,
    dest_folder: Path | str | None = None,
    text: str = "",
) -> bool:
    """Append one event to the journal ("publish", "import", "connect", "update", "error"); *text*: a comment."""
    return _journal().log_event(user, action, project, filename, path, dest_folder, text)


def log_publish(user: str, filename: str, project: str, dest_folder: Path | str | None = None, soft: str = "") -> bool:
    """Log a publish and emit PUBLISH_DONE (Flows OnPublish, phone notifications)."""
    return _journal().log_publish(user, filename, project, dest_folder, soft)


def get_all_events(
    limit: int = 50,
    user: str | None = None,
    action: str | None = None,
    project: str | None = None,
    path: Path | None = None,
) -> list[Entry]:
    """The newest *limit* journal events matching the filters."""
    return _journal().events(limit, user, action, project, path)


def get_events_and_unread(
    limit: int = 50,
    user: str | None = None,
    action: str | None = None,
    project: str | None = None,
    path: Path | None = None,
    sig: StatSignature | None = None,
) -> tuple[list[Entry], int]:
    """(filtered events with their read flag, unread count of the whole journal), in one read."""
    return _journal().events_and_unread(limit, user, action, project, path, sig)


def mark_as_read(event_id: str, path: Path | None = None) -> bool:
    """Mark one journal event read; False when it is not in the hot log."""
    return _journal().mark_read(event_id, path)


def mark_all_as_read(path: Path | None = None) -> bool:
    """Mark every journal event of the hot log read."""
    return _journal().mark_all_read(path)


def read_archive_events(archive_stem: str, limit: int = 200, offset: int = 0) -> tuple[list[Entry], bool]:
    """(older entries newest first, has_more) of a feed's monthly archives (ARCHIVE_STEM_*)."""
    return Feeds(_store(), FluxFiles()).read_archive(archive_stem, limit, offset)


# ── team chat ────────────────────────────────────────────────────────────────


def get_user_list() -> list[str]:
    """The artists of the pipe: the folders of FLUX_ROOT/user_spec/ (for @ping autocomplete), sorted."""
    try:
        return sorted(folder.name for folder in paths.get_users_dir().iterdir() if folder.is_dir())
    except (OSError, RuntimeError):
        return []


def resolve_chat_path(project: str | None) -> Path:
    """The chat log of *project*; ValueError for an unsafe name, FileNotFoundError for an unknown project."""
    return _team_chat().chat_file(project)


def send_message(
    user: str,
    message: str,
    project: str | None = None,
    path: Path | None = None,
    *,
    channel: str | None = None,
    reply_to: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    notify_all: bool = False,
    audience: Audience | None = None,
    quiet: Audience | None = None,
) -> bool:
    """Post a message to the chat of *project*; True when it was written (post_message gives its id)."""
    message_id = post_message(
        user,
        message,
        project,
        path,
        channel=channel,
        reply_to=reply_to,
        attachments=attachments,
        notify_all=notify_all,
        audience=audience,
        quiet=quiet,
    )
    return message_id is not None


def post_message(
    user: str,
    message: str,
    project: str | None = None,
    path: Path | None = None,
    *,
    channel: str | None = None,
    reply_to: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    notify_all: bool = False,
    audience: Audience | None = None,
    via: str | None = None,
    discord: str | None = None,
    at: datetime | None = None,
    quiet: Audience | None = None,
) -> str | None:
    """Post a message to the chat of *project*; its id, None on failure (see TeamChat.post)."""
    return _team_chat().post(
        user,
        message,
        project,
        path,
        channel=channel,
        reply_to=reply_to,
        attachments=attachments,
        notify_all=notify_all,
        audience=audience,
        via=via,
        discord=discord,
        at=at,
        quiet=quiet,
    )


def edit_message(
    user: str,
    msg_id: str,
    message: str,
    project: str | None = None,
    path: Path | None = None,
    *,
    from_discord: bool = False,
) -> str | None:
    """Change the text of one's own message (KeyError, PermissionError, ValueError, see TeamChat.edit)."""
    return _team_chat().edit(user, msg_id, message, project, path, from_discord=from_discord)


def delete_message(
    user: str,
    msg_id: str,
    project: str | None = None,
    path: Path | None = None,
    *,
    is_lead: bool = False,
    from_discord: bool = False,
) -> str | None:
    """Delete one's own message, or any for a lead (KeyError, PermissionError, see TeamChat.delete)."""
    return _team_chat().delete(user, msg_id, project, path, is_lead=is_lead, from_discord=from_discord)


def get_messages(limit: int = 100, project: str | None = None, path: Path | None = None) -> list[Entry]:
    """The last *limit* messages of *project*, oldest first."""
    return _team_chat().messages(limit, project, path)


# ── @mentions ────────────────────────────────────────────────────────────────


def mentioned_artists(text: str, author: str) -> list[str]:
    """The artists written as @name in *text*: real ones, old names followed, never *author*."""
    # Most texts name nobody: the user_spec/ folder of the share is not listed for them.
    if not parse_pings(text):
        return []
    return mention_targets(text, author, get_user_list(), AccountNames())


def record_mentions(
    from_user: str,
    msg_id: str,
    text: str,
    date: str | None = None,
    time: str | None = None,
    project: str | None = None,
    *,
    notify_kind: str = "mention",
    notify_detail: str = "",
    notify_entity: str = "",
    notify_text: str | None = None,
    audience: Audience | None = None,
) -> None:
    """An unread mention for each artist @named in *text*, and the MENTIONS event (see Mentions.record)."""
    _mentions().record(
        from_user,
        msg_id,
        text,
        date,
        time,
        project,
        notify_kind=notify_kind,
        notify_detail=notify_detail,
        notify_entity=notify_entity,
        notify_text=notify_text,
        audience=audience,
    )


def get_mentions(user: str, unread_only: bool = False, path: Path | None = None) -> list[Entry]:
    """The mentions addressed to *user*, newest first."""
    return _mentions().for_user(user, unread_only, path)


def get_mentions_and_unread(
    user: str, unread_only: bool = False, path: Path | None = None, sig: StatSignature | None = None
) -> tuple[list[Entry], int]:
    """(the mentions of *user*, how many are unread), in one read."""
    return _mentions().for_user_and_unread(user, unread_only, path, sig)


def mark_mentions_read(user: str, path: Path | None = None) -> bool:
    """Mark every mention addressed to *user* read."""
    return _mentions().mark_read(user, path)


# ── personal notifications ───────────────────────────────────────────────────


def assignments(production: Mapping[str, Any], user: str, aliases: dict[str, str] | None = None) -> Assignments:
    """The (entity, step) pairs assigned to *user* in a production document."""
    return assignments_of(production, user, AccountNames(aliases))


def reason_for(event: Entry, *, project: str, favorites: list[str], assigned: Assignments) -> str | None:
    """Why a journal event concerns the artist ("followed_shot", "favorite", "assigned"), or None."""
    return reason_of(
        event, project=project, favorites=favorites, assigned=assigned, parse_file=parse_published_filename
    )


def personal_feed(
    events_of_project: list[Entry], *, project: str, scope: str, favorites: list[str], assigned: Assignments
) -> list[Entry]:
    """The events of *project* with their reason; scope "self" keeps only the ones that concern the artist."""
    return personal_feed_of(
        events_of_project,
        project=project,
        scope=scope,
        favorites=favorites,
        assigned=assigned,
        names=AccountNames(),
        parse_file=parse_published_filename,
    )


# ── wiring ───────────────────────────────────────────────────────────────────


def _store() -> FeedStore:
    return get_repository()


def _journal() -> Journal:
    return Journal(_store(), FluxFiles(), AccountNames(), events.emit)


def _mentions() -> Mentions:
    return Mentions(_store(), FluxFiles(), AccountNames(), events.emit, get_user_list)


def _team_chat() -> TeamChat:
    names = AccountNames()
    mentions = Mentions(_store(), FluxFiles(), names, events.emit, get_user_list)
    return TeamChat(_store(), FluxFiles(), names, mentions)
