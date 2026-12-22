"""Action buttons and menus under a bot DM (ADR 0091): their ids, their Discord components, the item they act on.

A DM about ONE task / retake or ONE calendar proposal carries Discord message components:
    task, retake        Valider (task status APPROVED), Refuser (RTK), menu "Donner a" (assignee);
                        Valider / Refuser: project lead or supervisor only
    calendar proposal   Valider (accept), Refuser (decline), menu "Decaler" (+1, +2, +7, +14 days)
No new state: the existing Production statuses and calendar answers. A digest, a mention and a publish get no buttons.

custom_id (100 chars max): "fx|<op>|<project hash>|<a>|<b>"
    ok / no / give      a = entity id, b = task detail key   (give: the artist is the menu value)
    acc / dec / post    a = calendar item id                 (post: the days are the menu value)
The project hash keeps a click on a DM of another project (same bot) from writing here. Pure, no I/O.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from flux_runtime.json_files import JsonEntry

from flux_notify.core.events import entity_labels
from flux_notify.core.json_shapes import entry

PREFIX = "fx"
SEP = "|"
MAX_ID = 100
MAX_OPTIONS = 25  # Discord string select limit
POSTPONE_DAYS = (1, 2, 7, 14)
TASK_STATUS = {"ok": "APPROVED", "no": "RTK"}
CALENDAR_ACTION = {"acc": "accept", "dec": "decline", "post": "postpone"}
CALENDAR_WORDS = {"acc": "a accepte", "dec": "a refuse", "post": "a decale puis accepte"}

# Discord component types and button styles.
_ROW, _BUTTON, _SELECT = 1, 2, 3
_GREEN, _RED = 3, 4


@dataclass(frozen=True)
class ButtonId:
    """A parsed custom_id."""

    op: str
    project_key: str
    a: str
    b: str


def project_key(project: str) -> str:
    """The short hash of *project* carried by every button id."""
    return hashlib.sha1((project or "").upper().encode("utf-8")).hexdigest()[:8]


def make_id(op: str, project: str, a: str, b: str = "") -> str:
    """The custom_id of one button or menu."""
    return SEP.join((PREFIX, op, project_key(project), a, b))


def parse_id(custom_id: str) -> ButtonId | None:
    """The parts of a custom_id, None when it is not a FLUX button."""
    parts = str(custom_id or "").split(SEP)
    if len(parts) != 5 or parts[0] != PREFIX or parts[1] not in (*TASK_STATUS, "give", *CALENDAR_ACTION):
        return None
    return ButtonId(op=parts[1], project_key=parts[2], a=parts[3], b=parts[4])


def task_components(event: JsonEntry, artists: Sequence[str]) -> list[JsonEntry]:
    """Valider / Refuser and the "Donner a" menu of a task or retake event; [] when its ids do not fit."""
    ref = entry(event.get("ref"))
    entity_id, key, project = str(ref.get("id") or ""), str(ref.get("task") or ""), event.get("project", "")
    if not entity_id or not key or SEP in entity_id + key:
        return []
    ok, no, give = (make_id(op, project, entity_id, key) for op in ("ok", "no", "give"))
    if not _fits(ok, no, give):
        return []
    rows: list[JsonEntry] = [
        {"type": _ROW, "components": [_button("Valider", _GREEN, ok), _button("Refuser", _RED, no)]}
    ]
    names = sorted(artists, key=str.lower)
    if names:
        rows.append({"type": _ROW, "components": [_select(give, "Donner a...", [(name, name) for name in names])]})
    return rows


def calendar_components(project: str, item: JsonEntry) -> list[JsonEntry]:
    """Valider / Refuser and the "Decaler" menu of one calendar proposal; [] when its ids do not fit."""
    item_id = str(item.get("id"))
    if SEP in item_id:
        return []
    accept, decline, postpone = (make_id(op, project, item_id) for op in ("acc", "dec", "post"))
    if not _fits(accept, decline, postpone):
        return []
    days: list[tuple[str, str]] = []
    for count in POSTPONE_DAYS:
        days.append((_days_label(count), str(count)))

    return [
        {"type": _ROW, "components": [_button("Valider", _GREEN, accept), _button("Refuser", _RED, decline)]},
        {"type": _ROW, "components": [_select(postpone, "Decaler...", days)]},
    ]


def item_span(item: JsonEntry) -> str:
    """ "start" or "start > end" of a calendar item, as a calendar event shows it."""
    start, end = item.get("start"), item.get("end")
    return str(start) if start == end else f"{start} > {end}"


def postpone_days(value: str) -> int:
    """The days of a "Decaler" menu value. Raises ValueError on an unknown duration."""
    try:
        days = int(value)
    except ValueError:
        raise ValueError("duree inconnue") from None
    if days not in POSTPONE_DAYS:
        raise ValueError("duree inconnue")
    return days


def shifted(item: JsonEntry, days: int) -> tuple[str, str]:
    """(start, end) of *item* moved by *days*."""
    shift = timedelta(days=days)
    start = (date.fromisoformat(item["start"]) + shift).isoformat()
    end = (date.fromisoformat(item["end"]) + shift).isoformat()
    return start, end


def find_entity(production: JsonEntry, entity_id: str) -> tuple[JsonEntry, str]:
    """(entity, label) of a shot or asset by id. Raises ValueError when it is gone."""
    found = entity_labels(production).get(entity_id)
    if found is None:
        raise ValueError("element introuvable dans Production (supprime ou renomme ?)")
    label, entity = found
    return entity, label


def _fits(*ids: str) -> bool:
    return all(len(custom_id) <= MAX_ID for custom_id in ids)


def _button(label: str, style: int, custom_id: str) -> JsonEntry:
    return {"type": _BUTTON, "style": style, "label": label, "custom_id": custom_id}


def _select(custom_id: str, placeholder: str, options: list[tuple[str, str]]) -> JsonEntry:
    return {
        "type": _SELECT,
        "custom_id": custom_id,
        "placeholder": placeholder,
        "min_values": 1,
        "max_values": 1,
        "options": [{"label": label[:100], "value": value[:100]} for label, value in options[:MAX_OPTIONS]],
    }


def _days_label(days: int) -> str:
    if days < 7:
        return f"+{days} jour{'s' if days > 1 else ''}"
    return f"+{days // 7} semaine{'s' if days > 7 else ''}"
