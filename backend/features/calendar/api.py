"""Public door of calendar: the only module other code imports from features.calendar.

The engine is the flux_calendar brick (bricks/flux_calendar): commitments, proposals and their answers, and the
publishes of a date range. This door plugs into it what only the FLUX backend knows: the metadata repository that
holds calendar.json, the activity journal with its monthly archives, and the account aliases (renamed artists), also
used to show the stored names of the calendar items under the artists' current names.

The calendar is built at each call, so a test that patches core.repository_factory or core.paths is followed.
The function names are the ones callers used before the brick existed.
"""

from __future__ import annotations

import copy
from typing import Any, cast

from core.paths import get_activity_path, get_archive_path
from core.repository_factory import get_repository
from flux_calendar import CalendarError, CalendarForbidden, CalendarStore, TeamCalendar
from flux_calendar import publishes_between as brick_publishes_between
from flux_runtime.logs import get_logger

from features.accounts.api import load_aliases, resolve_user, same_user
from features.activity.api import ARCHIVE_STEM_ACTIVITY, get_all_events

__all__ = [
    "CalendarError",
    "CalendarForbidden",
    "create_item",
    "delete_item",
    "load_calendar",
    "publishes_between",
    "resolve_calendar_items",
    "respond_to_proposal",
    "save_calendar",
    "update_item",
]

log = get_logger(__name__)

# Repository collection of the rotated monthly logs.
ARCHIVE_COLLECTION = "feed_archive"

Document = dict[str, Any]
Item = dict[str, Any]


def load_calendar(project: str) -> Document:
    """The calendar of *project* ({"version", "items"}); an empty one when it was never written."""
    return _calendar().load(project)


def save_calendar(project: str, data: Document) -> None:
    """Write the calendar of *project*; raises OSError when the repository refused it."""
    _calendar().save(project, data)


def create_item(
    data: Document,
    by: str,
    title: str,
    owner: str,
    start: str,
    end: str | None = None,
    note: str = "",
    link: str = "",
) -> Item:
    """A commitment for yourself (accepted) or a proposal to *owner* (proposed)."""
    return _calendar().create_item(data, by, title, owner, start, end, note, link)


def respond_to_proposal(
    data: Document, item_id: str, by: str, action: str, start: str | None = None, end: str | None = None
) -> Item:
    """The owner answers a proposal: accept, postpone (later dates, then accepted) or decline."""
    return _calendar().respond(data, item_id, by, action, start, end)


def update_item(data: Document, item_id: str, by: str, **changes: str | None) -> Item:
    """Edit title, note, link, start, end or status; a change left None is kept."""
    return _calendar().update_item(data, item_id, by, **changes)


def delete_item(data: Document, item_id: str, by: str) -> Item:
    """Remove an item; only its author and its owner may."""
    return _calendar().delete_item(data, item_id, by)


def publishes_between(project: str, start: str, end: str) -> list[dict[str, Any]]:
    """Publishes of *project* from *start* to *end* (YYYY-MM-DD, inclusive), oldest first; ValueError on bad dates."""
    return brick_publishes_between(_FluxJournal(), project, start, end)


def resolve_calendar_items(items: list[Item]) -> list[Item]:
    """A copy of *items* with owner, created_by and history[].by under the artists' current names.

    Stored items are never rewritten on rename: a reader shows a copy, cached objects stay untouched.
    """
    aliases = load_aliases()
    shown = copy.deepcopy(items)
    if not aliases:
        return shown

    for item in shown:
        # calendar.json is written whole by clients: a row may be anything.
        if not isinstance(item, dict):
            continue
        _resolve_name_field(item, "owner", aliases)
        _resolve_name_field(item, "created_by", aliases)
        history: list[object] = item.get("history") or []
        for entry in history:
            _resolve_name_field(entry, "by", aliases)
    return shown


def _resolve_name_field(record: object, key: str, aliases: dict[str, str]) -> None:
    # Only a stored string is a name; anything else stays as written.
    if not isinstance(record, dict):
        return
    fields = cast("dict[str, object]", record)
    name = fields.get(key)
    if isinstance(name, str):
        fields[key] = resolve_user(name, aliases)


def _calendar() -> TeamCalendar:
    return TeamCalendar(_repository(), same_user)


def _repository() -> CalendarStore:
    return get_repository()


class _FluxJournal:
    """The FLUX activity journal: config/activite.json and its monthly archives in the repository."""

    def recent(self, project: str) -> list[dict[str, Any]]:
        return get_all_events(limit=1_000_000, action="publish", project=project, path=get_activity_path())

    def archived(self, month: str) -> list[dict[str, Any]]:
        try:
            data = _repository().get(ARCHIVE_COLLECTION, str(get_archive_path(ARCHIVE_STEM_ACTIVITY, month)))
        except Exception as exc:  # noqa: BLE001 - an unreadable archive only hides old publishes
            log.warning("Calendar: archive %s unreadable: %s", month, exc)
            return []

        return cast("list[dict[str, Any]]", data) if isinstance(data, list) else []
