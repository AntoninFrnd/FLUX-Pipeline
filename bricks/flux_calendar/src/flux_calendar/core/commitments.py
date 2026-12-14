"""Commitments of the team calendar: who commits to produce what, and when.

An artist puts their own commitments on the calendar (title, dates, optional link to an asset, shot or task), or
proposes one to someone else. The person asked accepts, pushes the dates later and accepts, or declines. Everyone
sees everyone's commitments: you commit in front of the team.

Every operation changes the calendar document it is given and returns the item; loading and saving the document
is the caller's job. An item:
    {id, title, note, link, owner, created_by, start, end (YYYY-MM-DD),
     status: proposed | accepted (not started) | in_progress | done | declined,
     created_at, updated_at, history: [{at, by, action, start?, end?}]}
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any, cast

from flux_calendar.core.errors import CalendarError, CalendarForbidden
from flux_calendar.core.ports import Document, Item, SameUser

SCHEMA_VERSION = 1
STATUSES = ("proposed", "accepted", "in_progress", "done", "declined")

# Progress the owner sets: not started (red), in progress (orange), done (green).
PROGRESS = ("accepted", "in_progress", "done")
PROGRESS_ACTIONS = {"accepted": "reopen", "in_progress": "start", "done": "done"}

ANSWERS = ("accept", "postpone", "decline")

MAX_TITLE = 200
MAX_NOTE = 4000
MAX_HISTORY = 50


def with_defaults(stored: object) -> Document:
    """The calendar document read from the store, with its item list and current schema version."""
    document: Document = dict(cast("Document", stored)) if isinstance(stored, dict) else {}
    document.setdefault("items", [])
    document["version"] = SCHEMA_VERSION
    return document


def create_item(
    document: Document,
    by: str,
    title: str,
    owner: str,
    start: str,
    end: str | None,
    note: str,
    link: str,
    same_user: SameUser,
) -> Item:
    """A commitment for yourself (accepted) or a proposal to someone else (proposed); an empty owner is *by*."""
    title = _title(title)
    owner = owner.strip() or by
    first_day, last_day = _dates(start, end)
    is_own = _same(owner, by, same_user)

    item: Item = {
        "id": f"cal_{uuid.uuid4().hex[:10]}",
        "title": title,
        "note": note[:MAX_NOTE],
        "link": link.strip()[:MAX_TITLE],
        "owner": owner,
        "created_by": by,
        "start": first_day,
        "end": last_day,
        "status": "accepted" if is_own else "proposed",
        "created_at": _now(),
    }
    _record(item, by, "create" if is_own else "propose", start=first_day, end=last_day)

    document["items"].append(item)
    return item


def respond(
    document: Document,
    item_id: str,
    by: str,
    action: str,
    start: str | None,
    end: str | None,
    same_user: SameUser,
) -> Item:
    """The person asked answers a proposal: accept, postpone (new dates, then accepted) or decline."""
    item = _find(document, item_id)
    if not _same(item.get("owner", ""), by, same_user):
        raise CalendarForbidden("Seule la personne concernee repond a une proposition")

    if action == "accept":
        item["status"] = "accepted"
        _record(item, by, "accept")
        return item

    if action == "decline":
        item["status"] = "declined"
        _record(item, by, "decline")
        return item

    if action != "postpone":
        raise CalendarError(f"Reponse inconnue : {action!r}")

    first_day, last_day = _dates(start or item["start"], end or item["end"])
    if first_day < item["start"]:
        raise CalendarError("Decaler = repousser : la nouvelle date doit etre apres l'actuelle")

    item["start"], item["end"], item["status"] = first_day, last_day, "accepted"
    _record(item, by, "postpone", start=first_day, end=last_day)
    return item


def update_item(
    document: Document,
    item_id: str,
    by: str,
    same_user: SameUser,
    *,
    title: str | None = None,
    note: str | None = None,
    link: str | None = None,
    start: str | None = None,
    end: str | None = None,
    status: str | None = None,
) -> Item:
    """Edit title, note, link, dates or progress; a field left None is kept.

    The owner edits anything; the author of a proposal edits it until it is answered; only the owner sets progress.
    """
    item = _find(document, item_id)
    is_owner = _same(item.get("owner", ""), by, same_user)
    is_author = _same(item.get("created_by", ""), by, same_user)
    if not is_owner and not (is_author and item.get("status") == "proposed"):
        raise CalendarForbidden("Seule la personne engagee modifie cet engagement")

    if title is not None:
        item["title"] = _title(title)
    if note is not None:
        item["note"] = note[:MAX_NOTE]
    if link is not None:
        item["link"] = link.strip()[:MAX_TITLE]

    if start is not None or end is not None:
        _move(item, by, start or item["start"], end or item["end"])

    if status is not None:
        _set_progress(item, by, status, is_owner)

    item["updated_at"] = _now()
    return item


def delete_item(document: Document, item_id: str, by: str, same_user: SameUser) -> Item:
    """Remove an item; only its author and its owner may. Returns the removed item."""
    item = _find(document, item_id)
    may_delete = _same(item.get("owner", ""), by, same_user) or _same(item.get("created_by", ""), by, same_user)
    if not may_delete:
        raise CalendarForbidden("Seuls l'auteur et la personne engagee suppriment")

    document["items"] = [kept for kept in document["items"] if kept.get("id") != item_id]
    return item


def _move(item: Item, by: str, start: str, end: str) -> None:
    first_day, last_day = _dates(start, end)
    if (first_day, last_day) == (item["start"], item["end"]):
        return

    item["start"], item["end"] = first_day, last_day
    _record(item, by, "move", start=first_day, end=last_day)


def _set_progress(item: Item, by: str, status: str, is_owner: bool) -> None:
    if not is_owner:
        raise CalendarForbidden("Seule la personne engagee change le statut")

    # A proposal must be answered before it can progress, and a declined item stays declined.
    if status not in PROGRESS or item.get("status") not in PROGRESS:
        raise CalendarError(f"Statut refuse : {status!r}")

    if status != item.get("status"):
        item["status"] = status
        _record(item, by, PROGRESS_ACTIONS[status])


def _find(document: Document, item_id: str) -> Item:
    for item in document["items"]:
        if item.get("id") == item_id:
            return item

    raise CalendarError(f"Engagement introuvable : {item_id}")


def _record(item: Item, by: str, action: str, **dates: str) -> None:
    """Append one history line, keeping the last MAX_HISTORY."""
    history: list[dict[str, Any]] = item.setdefault("history", [])
    history.append({"at": _now(), "by": by, "action": action, **dates})
    item["history"] = history[-MAX_HISTORY:]
    item["updated_at"] = _now()


def _same(first: object, second: object, same_user: SameUser) -> bool:
    return same_user(str(first or "").strip(), str(second or "").strip())


def _title(title: str) -> str:
    title = title.strip()[:MAX_TITLE]
    if not title:
        raise CalendarError("Titre obligatoire")
    return title


def _dates(start: str, end: str | None) -> tuple[str, str]:
    """(first day, last day) as YYYY-MM-DD; no end means a single day."""
    first_day = _day(start, "debut")
    last_day = _day(end or start, "fin")
    if last_day < first_day:
        raise CalendarError("La fin est avant le debut")
    return first_day, last_day


def _day(value: str, field: str) -> str:
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError as exc:
        raise CalendarError(f"{field} invalide : {value!r} (attendu AAAA-MM-JJ)") from exc


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
