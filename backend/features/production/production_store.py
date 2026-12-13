# production_store.py — read/write production.json for a project.
#
# production.json holds the planning layer: sequences, shots, assets, steps,
# notes, retakes. Never duplicates disk data. Publishes are matched at read
# time by reconcile.py, not stored here.

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from typing import Any

from core.logger import get_logger
from core.repository_factory import get_repository
from flux_naming.naming import format_token

log = get_logger(__name__)

# Metadata frontier (V5 Phase 1a): production.json is one document in the
# "production" collection, keyed by project name. The factory resolves it to
# get_project_production_path(); no store here touches json_manager directly.
_COLLECTION = "production"

SCHEMA_VERSION = 1

# Serialises writers of this process (HTTP routes, bot thread) so that the
# version check and the write of save_production_if are one step.
_WRITE_LOCK = threading.RLock()


class StaleProductionError(Exception):
    """The store moved since the caller loaded it. *current* is the stored doc."""

    def __init__(self, current: dict, version: str) -> None:
        super().__init__("production.json changed since it was loaded")
        self.current = current
        self.version = version


def version_of(data: dict) -> str:
    """Content hash of a production document, not stored in it. Same value on every
    backend, and an identical rewrite does not move it (a file stat would)."""
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def default_schema() -> dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "sequences": [],
        "shots": [],
        "assets": [],
        "asset_groups": [],
    }


def load_production(project_name: str) -> dict[str, Any]:
    """Read production.json for *project_name*, or return the default schema.

    Missing keys are healed against the default schema so callers can rely on
    every top-level list being present.
    """
    data = get_repository().get(_COLLECTION, project_name)
    if not isinstance(data, dict):
        return default_schema()
    return _heal(data)


def save_production(project_name: str, data: dict[str, Any]) -> bool:
    """Write production.json atomically. Returns True on success."""
    with _WRITE_LOCK:
        ok = get_repository().set(_COLLECTION, project_name, _heal(data))
    if not ok:
        log.error("Failed to write production.json for project %r", project_name)
    return ok


def save_production_if(project_name: str, data: dict, base_version: str | None) -> str | None:
    """save_production only when the store still is at *base_version* (None: no check).
    Returns the new version, None when the write failed. Raises StaleProductionError."""
    with _WRITE_LOCK:
        if base_version:
            current = load_production(project_name)
            version = version_of(current)
            if version != base_version:
                raise StaleProductionError(current, version)
        if not save_production(project_name, data):
            return None
        return version_of(load_production(project_name))


def _heal(data: dict) -> dict:
    """Ensure the returned dict carries every top-level field of the schema."""
    base = default_schema()
    for key, val in base.items():
        data.setdefault(key, val)
    data["version"] = SCHEMA_VERSION
    return data


# ── id helpers ───────────────────────────────────────────────────────────────

def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


# ── pure mutation helpers ────────────────────────────────────────────────────
# These operate on *data* in place and return the affected entity for the caller.
# Schema (ADR 0097, 2026-11-30): values are lowercase token values (folder names);
# a sequence / shot also carries a free display ``label``. The planning rows of an
# entity are its ``steps`` ({name, step_tokens, known_tasks}); their progress lives in
# ``step_details`` keyed by the row name.

def _tok(value: str) -> str:
    return format_token(value or "")


def add_asset(
    data: dict,
    type_: str,
    name: str,
    group_id: str | None = None,
    origin: str = "user",
) -> dict:
    asset = {
        "id": new_id("asset"),
        "type": _tok(type_),
        "name": _tok(name),
        "group_id": group_id,
        "order": len(data["assets"]),
        "origin": origin,
        "steps": [],
        "step_details": {},
    }
    data["assets"].append(asset)
    return asset


def find_asset(data: dict, type_: str, name: str) -> dict | None:
    typ, nm = _tok(type_), _tok(name)
    for a in data["assets"]:
        if a.get("type") == typ and a.get("name") == nm:
            return a
    return None


def add_sequence(data: dict, name: str, origin: str = "user", label: str = "") -> dict:
    seq = {
        "id": new_id("seq"),
        "name": _tok(name),
        "label": label,
        "order": len(data["sequences"]),
        "origin": origin,
        "steps": [],
        "assets": [],
        "step_details": {},
        "notes": "",
    }
    data["sequences"].append(seq)
    return seq


def find_sequence(data: dict[str, Any], name: str) -> dict[str, Any] | None:
    nm = _tok(name)
    for s in data["sequences"]:
        if s.get("name") == nm:
            return s
    return None


def add_shot(data: dict[str, Any], seq_id: str, name: str, origin: str = "user", label: str = "") -> dict[str, Any]:
    shot = {
        "id": new_id("shot"),
        "seq_id": seq_id,
        "name": _tok(name),
        "label": label,
        "order": len([s for s in data["shots"] if s.get("seq_id") == seq_id]),
        "origin": origin,
        "inherit_steps": True,
        "inherit_assets": True,
        "steps": [],
        "assets": [],
        "step_details": {},
    }
    data["shots"].append(shot)
    return shot


def find_shot(data: dict[str, Any], seq_id: str, name: str) -> dict[str, Any] | None:
    nm = _tok(name)
    for s in data["shots"]:
        if s.get("seq_id") == seq_id and s.get("name") == nm:
            return s
    return None


def add_asset_group(data: dict, type_: str, name: str) -> dict:
    grp = {
        "id": new_id("g"),
        "type": _tok(type_),
        "name": _tok(name),
        "order": len(data["asset_groups"]),
    }
    data["asset_groups"].append(grp)
    return grp


def add_step(
    entity: dict,
    name: str,
    step_tokens: list[str] | None = None,
    origin: str = "user",
) -> dict:
    """Append a planning step row to *entity* (asset, shot or seq). Returns the new row."""
    steps = entity.setdefault("steps", [])
    row = {
        "id": new_id("t"),
        "name": _tok(name),
        "order": len(steps),
        "step_tokens": [_tok(t) for t in (step_tokens or []) if t],
        "known_tasks": [],
        "origin": origin,
    }
    steps.append(row)
    return row


def find_step(entity: dict, step: str) -> dict | None:
    """The first planning row of *entity* whose step_tokens contain *step*."""
    st = _tok(step)
    for row in entity.get("steps", []):
        if st in row.get("step_tokens", []):
            return row
    return None


def add_known_task(row: dict, task: str) -> bool:
    """Add *task* to row.known_tasks if new. Returns True when added."""
    val = _tok(task)
    if not val:
        return False
    known = row.setdefault("known_tasks", [])
    if val in known:
        return False
    known.append(val)
    return True


def update_step_detail(entity: dict[str, Any], key: str, patch: dict[str, Any]) -> dict[str, Any]:
    """Merge *patch* into entity.step_details[key]. *key* is a row name ("anim") or a
    row + task ("anim|blocking"). Returns the detail dict."""
    details = entity.setdefault("step_details", {})
    detail = details.setdefault(str(key), {"notes": "", "progress": "", "links": [], "retakes": []})
    detail.update(patch)
    return detail


def add_retake(
    entity: dict, step_name: str, text: str, author: str, date: str
) -> dict:
    detail = update_step_detail(entity, step_name, {})
    retake = {
        "id": new_id("r"),
        "text": text,
        "author": author,
        "date": date,
        "status": "open",
    }
    detail.setdefault("retakes", []).append(retake)
    return retake


def add_shot_retake_comment(data: dict, seq: str, shot: str, step: str, text: str,
                            author: str, date: str, time: str) -> dict:
    """Append a 'retake' comment (the kind the step panel and the home "Tes retakes" read)
    to step row *step* of shot *seq*/*shot* (ADR 0083, shotboard idea sent to Production).
    *step* must be one of the shot's rows (its own, or its sequence's when inherited).
    Raises ValueError when the shot or the step is unknown or the text is empty."""
    text = (text or "").strip()
    if not text:
        raise ValueError("retake vide")
    seq_entry = find_sequence(data, seq)
    shot_entry = None if seq_entry is None else find_shot(data, seq_entry.get("id"), shot)
    if shot_entry is None:
        raise ValueError(f"shot {seq}/{shot} introuvable dans Production")
    rows = list(shot_entry.get("steps") or [])
    if shot_entry.get("inherit_steps", True):
        rows += list(seq_entry.get("steps") or [])
    name = next((str(r.get("name")) for r in rows if r.get("name") == _tok(step)), None)
    if name is None:
        raise ValueError(f"step {step} inconnu pour {seq}/{shot}")
    detail = shot_entry.setdefault("step_details", {}).setdefault(name, {})
    comment = {"id": new_id("c"), "text": text[:10_000], "author": author or "unknown",
               "date": date, "time": time, "kind": "retake"}
    detail.setdefault("comments", []).append(comment)
    return comment


def collect_project_step_tokens(data: dict) -> list[str]:
    """Every step token used by a planning row (for suggestions)."""
    seen: set[str] = set()
    for entity in data["assets"] + data["shots"]:
        for row in entity.get("steps", []):
            seen.update(row.get("step_tokens", []))
    return sorted(seen)
