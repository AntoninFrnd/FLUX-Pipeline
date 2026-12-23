"""Tombstones: a deleted or renamed sequence / shot stays gone (2026-09-27).

Live: a deleted shot came back a few seconds later with its folder. Two paths rebuilt it: reconcile re-created
the entity from its old publish events (then the next save's create-only sync re-created the folder), and a
stale client (another window, another machine on OneDrive) saved a planning that still held it. A delete now
records a tombstone in production.json ("archived"): reconcile skips the publishes made before it, and a save
cannot bring back an archived entity id. A shot re-created later by name gets a new id and new publishes, so it
lives.

A rename leaves a tombstone on the old name too (no ids, so nothing is dropped) with a ``renamed`` link, so a
stale save that still holds the old name is corrected.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from flux_naming.naming import validate_token

from flux_production.core.planning import find_asset, token
from flux_production.core.ports import Document, listed

ARCHIVED_KEY = "archived"
# Tombstones kept in production.json (oldest dropped first).
MAX_TOMBSTONES = 500

NUMBER_PATTERN = re.compile(r"^\d+$")


def stamp_now() -> str:
    """The current minute, shaped like an activity event ``date + ' ' + time`` so both compare as text."""
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def remove_entity(production: Document, kind: str, seq: str, shot: str = "", at: str | None = None) -> list[str]:
    """Remove a sequence (with its shots) or a shot from *production*, record its tombstone, return the ids."""
    seq_name, shot_name = token(seq), token(shot)
    seq_ids = {sequence.get("id") for sequence in production.get("sequences", []) if sequence.get("name") == seq_name}

    removed: set[Any] = set()
    if kind == "seq":
        removed = set(seq_ids)
        removed |= {entry.get("id") for entry in production.get("shots", []) if entry.get("seq_id") in seq_ids}
        production["sequences"] = [entry for entry in production.get("sequences", []) if entry.get("id") not in removed]
    elif kind == "shot":
        for entry in production.get("shots", []):
            if entry.get("seq_id") in seq_ids and entry.get("name") == shot_name:
                removed.add(entry.get("id"))
    else:
        return []

    production["shots"] = [entry for entry in production.get("shots", []) if entry.get("id") not in removed]
    removed_ids = sorted(entity_id for entity_id in removed if entity_id)
    tombstone: Document = {
        "kind": kind,
        "seq": seq_name,
        "shot": shot_name if kind == "shot" else "",
        "ids": removed_ids,
        "at": at or stamp_now(),
    }
    _record(production, tombstone)
    return removed_ids


def is_archived(production: Document, seq: str, shot: str, when: str) -> bool:
    """True when a publish of *seq* / *shot* dated *when* ("YYYY-MM-DD HH:MM") predates its deletion."""
    seq_name, shot_name = token(seq), token(shot)
    for tombstone in listed(production.get(ARCHIVED_KEY)):
        if tombstone.get("seq") != seq_name:
            continue
        if tombstone.get("kind") == "shot" and tombstone.get("shot") != shot_name:
            continue
        if (when or "") <= (tombstone.get("at") or ""):
            return True
    return False


def keep_archived_out(production: Document, previous: Document | None) -> int:
    """Before a save: keep the tombstones of *previous*, drop every entity an archive removed.

    A stale client does not know the latest tombstones, so they are merged back. Returns the number of
    entities dropped.
    """
    tombstones = _merged_tombstones(production, previous)
    if not tombstones:
        return 0
    production[ARCHIVED_KEY] = tombstones[-MAX_TOMBSTONES:]

    _follow_renames(production, previous, tombstones)

    dead: set[Any] = set()
    for tombstone in tombstones:
        dead.update(listed(tombstone.get("ids")))
    before = len(production.get("sequences", [])) + len(production.get("shots", []))
    production["sequences"] = [entry for entry in production.get("sequences", []) if entry.get("id") not in dead]
    live_seq_ids = {entry.get("id") for entry in production["sequences"]}
    live_shots: list[Any] = []
    for entry in production.get("shots", []):
        if entry.get("id") in dead:
            continue

        if entry.get("seq_id") in live_seq_ids:
            live_shots.append(entry)
    production["shots"] = live_shots
    return before - len(production["sequences"]) - len(production["shots"])


def rename_in_production(production: Document, kind: str, seq: str, shot: str, new: str) -> None:
    """Rename a sequence / shot in *production* and tombstone the old name.

    Raises ValueError for an unknown entity, a name that is not a number or a name already taken.
    """
    seq, shot, new = token(seq), token(shot), token(new)
    entity = _rename_target(production, kind, seq, shot, new)
    entity["name"] = new

    tombstone: Document = {
        "kind": kind,
        "seq": seq,
        "shot": shot if kind == "shot" else "",
        "ids": [],
        "at": stamp_now(),
        "renamed": {"id": entity.get("id", ""), "to": new},
    }
    _record(production, tombstone)


def rename_asset_in_production(production: Document, type_: str, name: str, new: str) -> None:
    """Rename an asset in *production*. The shots that cast it follow: they link it by id.

    Raises ValueError for an unknown asset, an invalid name or a name already taken.
    """
    asset = find_asset(production, type_, name)
    if asset is None:
        raise ValueError(f"Asset inconnu : {type_} {name}")

    new_name = token(new)
    problem = validate_token(new_name)
    if problem:
        raise ValueError(f"Nom invalide : {new} (lettres et chiffres seulement)")
    # A name belongs to one asset of the project, whatever its type.
    for other in production.get("assets", []):
        if other is not asset and other.get("name") == new_name:
            raise ValueError(f"{new_name} existe déjà")

    asset["name"] = new_name
    asset["origin"] = "user"


def _record(production: Document, tombstone: Document) -> None:
    tombstones = production.setdefault(ARCHIVED_KEY, [])
    tombstones.append(tombstone)
    del tombstones[:-MAX_TOMBSTONES]


def _merged_tombstones(production: Document, previous: Document | None) -> list[Any]:
    tombstones = list(listed(production.get(ARCHIVED_KEY)))
    seen = {_tombstone_key(tombstone) for tombstone in tombstones}

    for tombstone in listed((previous or {}).get(ARCHIVED_KEY)):
        key = _tombstone_key(tombstone)
        if key not in seen:
            tombstones.append(tombstone)
            seen.add(key)

    tombstones.sort(key=lambda tombstone: tombstone.get("at") or "")
    return tombstones


def _tombstone_key(tombstone: Document) -> tuple[Any, ...]:
    return (tombstone.get("kind"), tombstone.get("seq"), tombstone.get("shot"), tombstone.get("at"))


def _follow_renames(production: Document, previous: Document | None, tombstones: list[Any]) -> None:
    """A renamed entity carries its new name, even in a stale save that still holds the old one.

    Without this the create-only sync rebuilds the old folder. Names of renamed entities belong to the server
    (only the rename route changes them): quick successive renames (1 -> 2 -> 100) share the same minute stamp,
    so replaying the chain is not enough, the stored name wins.
    """
    for tombstone in tombstones:
        renamed: Document = tombstone.get("renamed") or {}
        old_name = tombstone.get("shot") if tombstone.get("kind") == "shot" else tombstone.get("seq")
        key = "shots" if tombstone.get("kind") == "shot" else "sequences"
        for entity in production.get(key, []):
            if renamed.get("id") and entity.get("id") == renamed["id"] and entity.get("name") == old_name:
                entity["name"] = renamed.get("to") or entity["name"]

    renamed_ids: set[tuple[Any, Any]] = set()
    for tombstone in tombstones:
        if tombstone.get("renamed"):
            renamed_ids.add((tombstone.get("kind"), tombstone["renamed"].get("id")))
    stored = {("shot", entry.get("id")): entry.get("name") for entry in (previous or {}).get("shots", [])}
    stored.update({("seq", entry.get("id")): entry.get("name") for entry in (previous or {}).get("sequences", [])})

    for kind, key in (("shot", "shots"), ("seq", "sequences")):
        for entity in production.get(key, []):
            identity = (kind, entity.get("id"))
            if identity in renamed_ids and stored.get(identity):
                entity["name"] = stored[identity]


def _rename_target(production: Document, kind: str, seq: str, shot: str, new: str) -> Document:
    sequences = {entry.get("name"): entry for entry in production.get("sequences", [])}
    sequence = sequences.get(seq)
    if sequence is None:
        raise ValueError(f"Sequence inconnue : {seq}")
    if not NUMBER_PATTERN.match(new):
        raise ValueError(f"Nom invalide : {new} (un numero, ex. 010)")

    if kind == "seq":
        if new in sequences:
            raise ValueError(f"{new} existe deja")
        return sequence

    sequence_id = sequence.get("id")
    shots = [entry for entry in production.get("shots", []) if entry.get("seq_id") == sequence_id]
    if any(entry.get("name") == new for entry in shots):
        raise ValueError(f"{new} existe deja dans {seq}")
    target = next((entry for entry in shots if entry.get("name") == shot), None)
    if target is None:
        raise ValueError(f"Shot inconnu : {seq} {shot}")
    return target
