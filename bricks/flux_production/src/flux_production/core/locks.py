"""Lock a sequence / shot of the planning against edits and deletion (2026-09-30).

Anyone can lock or unlock; a lock blocks modification and deletion; unlocking asks to type "Understand" (same
gate as the advanced settings). A locked sequence protects its shots too. Tasks and comments of a locked shot
stay editable (that is the production work itself); only the sequence / shot records are frozen.

The lock lives on the entity: "locked": {"by": user, "at": iso}. Only set_lock changes it: a normal save can
neither add nor remove it, and keep_locked restores any locked record a save changed.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from datetime import UTC, datetime

from flux_production.core.ports import Document

LOCK_KEY = "locked"
UNLOCK_PHRASE = "Understand"
# Fields of a locked record that stay editable: step progress (status, assignee, comments live in
# step_details), free notes and the display order (reordering the neighbours shifts it).
EDITABLE_WHEN_LOCKED = ("step_details", "notes", "order")

IsFrozen = Callable[[Document], bool]


class LockedError(Exception):
    """An action targets a locked sequence / shot."""


def lock_of(production: Document, kind: str, seq: str, shot: str = "") -> Document | None:
    """The lock that protects this entity: its sequence's, else (for a shot) its own."""
    sequence = _sequence(production, seq)
    if sequence is not None and sequence.get(LOCK_KEY):
        return sequence[LOCK_KEY]

    if kind == "shot":
        found = _shot(production, seq, shot)
        if found is not None and found.get(LOCK_KEY):
            return found[LOCK_KEY]
    return None


def ensure_unlocked(production: Document, kind: str, seq: str, shot: str = "") -> None:
    """Raise LockedError when the entity (or, for a sequence, one of its shots) is locked."""
    lock = lock_of(production, kind, seq, shot)
    if lock:
        what = f"{seq} {shot}".strip()
        raise LockedError(f"{what} est verrouille par {lock.get('by') or '?'}")

    if kind != "seq":
        return
    sequence = _sequence(production, seq)
    if sequence is None:
        return
    for entry in production.get("shots", []):
        if entry.get("seq_id") == sequence.get("id") and entry.get(LOCK_KEY):
            raise LockedError(f"{seq} contient un shot verrouille ({entry.get('name')})")


def set_lock(
    production: Document, kind: str, seq: str, shot: str, locked: bool, user: str, phrase: str = ""
) -> Document:
    """Lock / unlock a sequence or shot and return it. Unlocking needs the phrase (PermissionError)."""
    entity = _sequence(production, seq) if kind == "seq" else _shot(production, seq, shot)
    if entity is None:
        raise ValueError(f"{kind} introuvable : {seq} {shot}".strip())

    if locked:
        entity[LOCK_KEY] = {"by": user, "at": datetime.now(UTC).isoformat(timespec="seconds")}
        return entity

    if phrase.strip() != UNLOCK_PHRASE:
        raise PermissionError(f"Tape {UNLOCK_PHRASE} pour deverrouiller")
    entity.pop(LOCK_KEY, None)
    return entity


def keep_locked(production: Document, previous: Document | None) -> list[str]:
    """Before a save: a locked record comes back exactly as stored (edited or removed by the client).

    No lock is added or dropped outside set_lock. Returns the names of the records restored.
    """
    previous = previous or {}
    locked_seq_ids = {entry.get("id") for entry in previous.get("sequences", []) if entry.get(LOCK_KEY)}

    def shot_is_frozen(entry: Document) -> bool:
        return bool(entry.get(LOCK_KEY)) or entry.get("seq_id") in locked_seq_ids

    restored: list[str] = []
    _guard(production, previous, "sequences", lambda entry: bool(entry.get(LOCK_KEY)), restored)
    _guard(production, previous, "shots", shot_is_frozen, restored)
    return restored


def keep_all_records(production: Document, previous: Document | None) -> list[str]:
    """Save of a junior (ADR 0064): every stored sequence / shot record comes back as stored, like a locked one.

    Task progress, notes and order stay editable; new records pass. Returns the names restored.
    """
    previous = previous or {}
    restored: list[str] = []
    for key in ("sequences", "shots"):
        _guard(production, previous, key, lambda _entry: True, restored)
    return restored


def _sequence(production: Document, seq: str) -> Document | None:
    return next((entry for entry in production.get("sequences", []) if entry.get("name") == seq), None)


def _shot(production: Document, seq: str, shot: str) -> Document | None:
    sequence = _sequence(production, seq)
    if sequence is None:
        return None
    return next(
        (
            entry
            for entry in production.get("shots", [])
            if entry.get("seq_id") == sequence.get("id") and entry.get("name") == shot
        ),
        None,
    )


def _guard(production: Document, previous: Document, key: str, is_frozen: IsFrozen, restored: list[str]) -> None:
    """Put back every frozen record of *previous* under *key*, editable fields taken from the client."""
    stored = {entry.get("id"): entry for entry in previous.get(key, [])}
    items = production.setdefault(key, [])
    present = {entry.get("id") for entry in items}

    for index, entry in enumerate(items):
        old = stored.get(entry.get("id"))
        if old is None or not is_frozen(old):
            # Lock state follows the stored one (none for a new or unlocked record).
            if old is not None and old.get(LOCK_KEY):
                entry[LOCK_KEY] = copy.deepcopy(old[LOCK_KEY])
            else:
                entry.pop(LOCK_KEY, None)
            continue

        kept = copy.deepcopy(old)
        for field in EDITABLE_WHEN_LOCKED:
            if field in entry:
                kept[field] = entry[field]
            else:
                kept.pop(field, None)
        # The lock itself is not compared: the client shows it with renamed artists resolved (locked.by,
        # ADR 0079), and only set_lock may change it anyway.
        if _without_lock(entry) != _without_lock(kept):
            restored.append(old.get("name") or str(old.get("id")))
        items[index] = kept

    for entity_id, old in stored.items():
        if entity_id not in present and is_frozen(old):
            items.append(copy.deepcopy(old))
            restored.append(old.get("name") or str(entity_id))


def _without_lock(entry: Document) -> Document:
    return {key: value for key, value in entry.items() if key != LOCK_KEY}
