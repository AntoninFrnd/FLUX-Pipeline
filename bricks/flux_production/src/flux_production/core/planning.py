"""The planning document of a project (production.json): schema, version, and the edits made on it.

production.json holds the planning layer: sequences, shots, assets, their step rows, notes and retakes. It
never duplicates disk data; publishes are matched at read time by reconcile.

Schema (ADR 0097): values are lowercase token values (folder names); a sequence / shot also carries a free
display ``label``. The planning rows of an entity are its ``steps`` ({name, step_tokens, known_tasks}); their
progress lives in ``step_details`` keyed by the row name. The edits below change the document in place and
return the entity they touched.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from flux_naming.naming import format_token

from flux_production.core.ports import Document

SCHEMA_VERSION = 1
RETAKE_TEXT_LIMIT = 10_000
RETAKE_STATUS = "RTK"


def default_schema() -> Document:
    """An empty planning."""
    return {
        "version": SCHEMA_VERSION,
        "sequences": [],
        "shots": [],
        "assets": [],
        "asset_groups": [],
    }


def heal(data: Document) -> Document:
    """*data* with every top-level field of the schema (missing lists added, version set)."""
    for key, value in default_schema().items():
        data.setdefault(key, value)
    data["version"] = SCHEMA_VERSION
    return data


def version_of(data: Document) -> str:
    """Content hash of a planning, not stored in it.

    Same value on every backend, and an identical rewrite does not move it (a file stat would).
    """
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def new_id(prefix: str) -> str:
    """A fresh entity id, e.g. ``shot_1a2b3c4d5e``."""
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def token(value: str) -> str:
    """The token value of *value* ("" stays "")."""
    return format_token(value or "")


def add_asset(data: Document, type_: str, name: str, group_id: str | None = None, origin: str = "user") -> Document:
    """Append an asset to the planning."""
    asset: Document = {
        "id": new_id("asset"),
        "type": token(type_),
        "name": token(name),
        "group_id": group_id,
        "order": len(data["assets"]),
        "origin": origin,
        "steps": [],
        "step_details": {},
    }
    data["assets"].append(asset)
    return asset


def find_asset(data: Document, type_: str, name: str) -> Document | None:
    """The asset *type_* / *name*, or None."""
    wanted_type, wanted_name = token(type_), token(name)
    for asset in data["assets"]:
        if asset.get("type") == wanted_type and asset.get("name") == wanted_name:
            return asset
    return None


def add_sequence(data: Document, name: str, origin: str = "user", label: str = "") -> Document:
    """Append a sequence to the planning."""
    sequence: Document = {
        "id": new_id("seq"),
        "name": token(name),
        "label": label,
        "order": len(data["sequences"]),
        "origin": origin,
        "steps": [],
        "assets": [],
        "step_details": {},
        "notes": "",
    }
    data["sequences"].append(sequence)
    return sequence


def find_sequence(data: Document, name: str) -> Document | None:
    """The sequence *name*, or None."""
    wanted = token(name)
    for sequence in data["sequences"]:
        if sequence.get("name") == wanted:
            return sequence
    return None


def add_shot(data: Document, seq_id: str, name: str, origin: str = "user", label: str = "") -> Document:
    """Append a shot to the sequence *seq_id*, last of its siblings."""
    siblings = [shot for shot in data["shots"] if shot.get("seq_id") == seq_id]
    shot: Document = {
        "id": new_id("shot"),
        "seq_id": seq_id,
        "name": token(name),
        "label": label,
        "order": len(siblings),
        "origin": origin,
        "inherit_steps": True,
        "inherit_assets": True,
        "steps": [],
        "assets": [],
        "step_details": {},
    }
    data["shots"].append(shot)
    return shot


def find_shot(data: Document, seq_id: str, name: str) -> Document | None:
    """The shot *name* of the sequence *seq_id*, or None."""
    wanted = token(name)
    for shot in data["shots"]:
        if shot.get("seq_id") == seq_id and shot.get("name") == wanted:
            return shot
    return None


def add_asset_group(data: Document, type_: str, name: str) -> Document:
    """Append an asset group."""
    group: Document = {
        "id": new_id("g"),
        "type": token(type_),
        "name": token(name),
        "order": len(data["asset_groups"]),
    }
    data["asset_groups"].append(group)
    return group


def add_step(entity: Document, name: str, step_tokens: list[str] | None = None, origin: str = "user") -> Document:
    """Append a planning step row to *entity* (asset, shot or sequence)."""
    steps = entity.setdefault("steps", [])
    row: Document = {
        "id": new_id("t"),
        "name": token(name),
        "order": len(steps),
        "step_tokens": [token(step) for step in (step_tokens or []) if step],
        "known_tasks": [],
        "origin": origin,
    }
    steps.append(row)
    return row


def find_step(entity: Document, step: str) -> Document | None:
    """The first planning row of *entity* whose step_tokens contain *step*."""
    wanted = token(step)
    for row in entity.get("steps", []):
        if wanted in row.get("step_tokens", []):
            return row
    return None


def add_known_task(row: Document, task: str) -> bool:
    """Add *task* to the row's known tasks; True when it was new."""
    value = token(task)
    if not value:
        return False

    known = row.setdefault("known_tasks", [])
    if value in known:
        return False
    known.append(value)
    return True


def update_step_detail(entity: Document, key: str, patch: Document) -> Document:
    """Merge *patch* into the step detail *key* of *entity* and return that detail.

    *key* is a row name ("anim") or a row and a task ("anim|blocking").
    """
    details = entity.setdefault("step_details", {})
    detail = details.setdefault(str(key), {"notes": "", "progress": "", "links": [], "retakes": []})
    detail.update(patch)
    return detail


def add_retake(entity: Document, step_name: str, text: str, author: str, date: str) -> Document:
    """Append an open retake to the step *step_name* of *entity*."""
    detail = update_step_detail(entity, step_name, {})
    retake: Document = {
        "id": new_id("r"),
        "text": text,
        "author": author,
        "date": date,
        "status": "open",
    }
    detail.setdefault("retakes", []).append(retake)
    return retake


def add_shot_retake_comment(
    data: Document, seq: str, shot: str, step: str, text: str, author: str, date: str, time: str
) -> Document:
    """Append a "retake" comment to the step row *step* of shot *seq* / *shot*, and send the step back to retake.

    It is the kind the step panel and the home "Tes retakes" read. *step* must be one of the shot's rows (its
    own, or its sequence's when inherited). Raises ValueError when the shot or the step is unknown or the text
    is empty.
    """
    text = (text or "").strip()
    if not text:
        raise ValueError("retake vide")

    sequence = find_sequence(data, seq)
    found = None if sequence is None else find_shot(data, sequence.get("id", ""), shot)
    if sequence is None or found is None:
        raise ValueError(f"shot {seq}/{shot} introuvable dans Production")

    rows = list(found.get("steps") or [])
    if found.get("inherit_steps", True):
        rows += list(sequence.get("steps") or [])
    name = _row_name(rows, token(step))
    if name is None:
        raise ValueError(f"step {step} inconnu pour {seq}/{shot}")

    detail = found.setdefault("step_details", {}).setdefault(name, {})
    comment: Document = {
        "id": new_id("c"),
        "text": text[:RETAKE_TEXT_LIMIT],
        "author": author or "unknown",
        "date": date,
        "time": time,
        "kind": "retake",
    }
    detail.setdefault("comments", []).append(comment)
    if _shot_step_has_status(data, name, RETAKE_STATUS):
        detail["status"] = RETAKE_STATUS
    return comment


def _shot_step_has_status(data: Document, step: str, status: str) -> bool:
    """False when the project took *status* out of the department of *step*; the default departments have them all."""
    tracking: Document = data.get("tracking") or {}
    departments: list[Document] = tracking.get("departments") or []
    for department in departments:
        if department.get("scope") == "shot" and step in department.get("step_tokens", []):
            return status in department.get("statuses", [])
    return True


def collect_project_step_tokens(data: Document) -> list[str]:
    """Every step token used by a planning row (for suggestions)."""
    seen: set[str] = set()
    for entity in data["assets"] + data["shots"]:
        for row in entity.get("steps", []):
            seen.update(row.get("step_tokens", []))
    return sorted(seen)


def _row_name(rows: list[Any], wanted: str) -> str | None:
    for row in rows:
        if row.get("name") == wanted:
            return str(row.get("name"))
    return None
