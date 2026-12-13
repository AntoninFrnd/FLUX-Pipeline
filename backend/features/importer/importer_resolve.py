# importer_resolve.py — token-based path resolution for the FLUX Importer HDA (ADR 0097).
#
# Called by routers/dcc.py endpoints; no Houdini dependency. An *entity* is a
# parse_filename()-shaped dict: asset {type, name} or shot {ep?, seq, shot}, plus
# {step, task, variant}. Its publish folder is the {variant} folder of the template
# (resolve_publish_path), holding vNNN/ and last/ (publish_layout), so import paths
# always match what the publisher wrote.

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from core.logger import get_logger
from core.paths import get_projects_dir
from core.tokens_store import load_tokens
from flux_naming.constants import (
    ASSETS_DIR, DEFAULT_VARIANT, LAST_LABEL, RESERVED_DIRS, SHOTS_DIR,
)
from flux_naming.naming import build_filename, get_base_name, is_version_label, project_token
from flux_naming.tokens import tasks_of
from core.publish_store import last_pointer as lp
from core.publish_store import publish_layout as pl
from core.publish_store.resolve import resolve_publish_path

log = get_logger(__name__)

# Keys of an entity; tokens sections the HDA dropdowns need.
ENTITY_KEYS = ("type", "name", "ep", "seq", "shot", "step", "task", "variant")
_IMPORT_TOKEN_SECTIONS = ("type", "name", "step", "step_shot", "task", "task_shot", "ep", "seq", "shot")

# ── backend-side TTL cache ────────────────────────────────────────────────────
_BCACHE: dict = {}
_BCACHE_TTL = 30.0  # seconds


def _bcached(key: str, fn, ttl: float = _BCACHE_TTL):
    now = time.monotonic()
    if key in _BCACHE:
        exp, val = _BCACHE[key]
        if now < exp:
            return val
    val = fn()
    _BCACHE[key] = (now + ttl, val)
    return val


# ── project listing ───────────────────────────────────────────────────────────

def get_project_list() -> list[str]:
    """Return names of all Flux projects found in the workspace."""
    return _bcached("projects", _scan_projects, ttl=20.0)


def _scan_projects() -> list[str]:
    try:
        return sorted(
            d.name for d in get_projects_dir().iterdir()
            if d.is_dir() and not d.name.startswith(".")
        )
    except OSError:
        return []


# ── token query ───────────────────────────────────────────────────────────────

def get_import_tokens(project_path: Path) -> dict[str, Any]:
    """Return token sections needed to populate the HDA dropdowns."""
    key = f"tokens:{project_path}"
    return _bcached(key, lambda: _load_tokens(project_path))


def _load_tokens(project_path: Path) -> dict:
    """Token sections of the importer menus, plus "tasks": {"asset"|"shot": {step: [tasks]}}."""
    tokens = load_tokens(project_path)
    out = {k: tokens.get(k) for k in _IMPORT_TOKEN_SECTIONS}
    out["tasks"] = {
        kind: {step: tasks_of(tokens, step, kind == "shot") for step in tokens.get(section) or []}
        for kind, section in (("asset", "step"), ("shot", "step_shot"))
    }
    return out


# ── entity → folder ───────────────────────────────────────────────────────────

def _entity(entity: dict) -> dict:
    """Lowercased copy with the default variant; ep/seq/shot make it a shot."""
    e = {k: str(entity.get(k) or "").strip().lower() for k in ENTITY_KEYS}
    e["variant"] = e["variant"] or DEFAULT_VARIANT
    e["is_shot"] = bool(e["seq"])
    return e


def _cache_key(entity: dict) -> str:
    e = _entity(entity)
    return ":".join(e[k] for k in ENTITY_KEYS)


def entity_base(project_path: Path, entity: dict[str, Any]) -> str:
    """Publish base of *entity*: project_..._step_task_variant (no version)."""
    e = _entity(entity)
    e["project"] = project_token(project_path)
    e["version"] = LAST_LABEL
    return get_base_name(build_filename(e))


def _resolve_folder(project_path: Path, entity: dict) -> Path | None:
    """{variant} publish folder of *entity*, None when its tokens are refused."""
    try:
        name = f"{entity_base(project_path, entity)}_{LAST_LABEL}"
    except KeyError:
        return None
    return resolve_publish_path(project_path, name)


# ── variant scan ──────────────────────────────────────────────────────────────

def get_available_variants(project_path: Path, entity: dict[str, Any]) -> list[str]:
    """Variant folders that exist on disk for *entity* (step + task), default first."""
    key = f"variants:{project_path}:{_cache_key(entity)}"
    return _bcached(key, lambda: _scan_variants(project_path, entity), ttl=15.0)


def _scan_variants(project_path: Path, entity: dict) -> list[str]:
    folder = _resolve_folder(project_path, {**entity, "variant": DEFAULT_VARIANT})
    result = [DEFAULT_VARIANT]
    if folder is None:
        return result
    try:
        found = sorted(
            d.name for d in folder.parent.iterdir()
            if d.is_dir() and not d.name.startswith(".") and d.name not in RESERVED_DIRS
        )
    except OSError:
        return result
    return result + [n for n in found if n != DEFAULT_VARIANT]


# ── version scan ──────────────────────────────────────────────────────────────

def _extract_ext(p: Path) -> str:
    """Data extension, compound ones included; a last .link reports its target's."""
    return lp.parse_published_name(p.name)[1].lower()


# Preference order when several formats exist for the same asset — pick the one a
# DCC importer can actually load. USD (pipeline interchange) first, DCC-native
# scenes (.ma/.mb/.hip) last. Lower rank = preferred.
_IMPORT_EXT_ORDER = (
    ".usd", ".usda", ".usdc", ".usdz",
    ".abc", ".bgeo.sc", ".bgeo", ".geo", ".obj", ".fbx",
)


def _import_ext_rank(ext: str) -> int:
    ext = ext.lower()
    try:
        return _IMPORT_EXT_ORDER.index(ext)
    except ValueError:
        # Unknown / DCC-native (.ma, .mb, .hip…) sort after all importable ones.
        return len(_IMPORT_EXT_ORDER) + (1 if ext in (".ma", ".mb", ".hip", ".hiplc") else 0)


def get_available_versions(project_path: Path, entity: dict[str, Any]) -> list[str]:
    """Version labels of *entity*: 'last' first when present, then vNNN descending.

    Falls back to ['last'] when nothing is published.
    """
    key = f"versions:{project_path}:{_cache_key(entity)}"
    return _bcached(key, lambda: _scan_versions(project_path, entity), ttl=15.0)


def _scan_versions(project_path: Path, entity: dict) -> list[str]:
    folder = _resolve_folder(project_path, entity)
    if folder is None or not folder.is_dir():
        return [LAST_LABEL]
    base = entity_base(project_path, entity)
    result: list[str] = [LAST_LABEL] if pl.last_extensions(folder, base) else []
    for _n, d in reversed(pl.version_dirs(folder)):
        if any(p.name.startswith(f"{base}_{d.name}") for p in d.iterdir() if p.is_file()):
            result.append(d.name)
    return result or [LAST_LABEL]


# ── path resolution ───────────────────────────────────────────────────────────

def _not_found(error: str) -> dict:
    return {"ok": False, "path": None, "ext": "", "exists": False, "error": error}


def resolve_import_path(project_path: Path, entity: dict[str, Any], version: str = LAST_LABEL) -> dict[str, Any]:
    """Find the file to load for *entity* at *version* ('last' or 'vNNN').

    Returns:
        ok      — whether a file was found
        path    — absolute path string, or None
        ext     — extension including leading dot
        exists  — True when the file exists on disk
        error   — description when ok is False
    A frame sequence adds is_sequence, first, last and frame_pattern (see _sequence_from_folder).
    """
    folder = _resolve_folder(project_path, entity)
    if folder is None:
        return _not_found("Cannot resolve pipeline path for given tokens")
    if not folder.is_dir():
        return _not_found(f"Pipeline folder does not exist: {folder}")

    base = entity_base(project_path, entity)
    version = (version or LAST_LABEL).strip().lower()

    if version == LAST_LABEL:
        # last/<base>_last.<ext> (layer or copy) or the target of its .link (ADR 0017).
        targets = [info["target"] for ext in pl.last_extensions(folder, base)
                   if (info := lp.read_last(folder, base, ext)) is not None]
        files = [t for t in targets if t.is_file()]
        if files:
            best = min(files, key=lambda p: _import_ext_rank(_extract_ext(p)))
            return {"ok": True, "path": str(best), "ext": _extract_ext(best), "exists": True}
        for t in targets:
            if t.is_dir():
                seq = _sequence_from_folder(t, f"{base}_{t.name}")
                if seq is not None:
                    return seq
        # A sequence published before its .link existed: the newest version holds it.
        versions = pl.version_dirs(folder)
        if versions:
            seq = _sequence_from_folder(versions[-1][1], f"{base}_{versions[-1][1].name}")
            if seq is not None:
                return seq
        return _not_found(f"No last for {base}")

    if not is_version_label(version):
        return _not_found(f"Invalid version: {version}")
    vdir = folder / version
    stem = f"{base}_{version}"
    if vdir.is_dir():
        files = [p for p in vdir.iterdir()
                 if p.is_file() and pl.is_listed(p.name)
                 and lp.parse_published_name(p.name)[0] == stem
                 and _extract_ext(p) != ".json"]
        if files:
            best = min(files, key=lambda p: _import_ext_rank(_extract_ext(p)))
            return {"ok": True, "path": str(best), "ext": _extract_ext(best), "exists": True}
        seq = _sequence_from_folder(vdir, stem)
        if seq is not None:
            return seq
    return _not_found(f"File not found: {version}/{stem}.*")


_FRAME_RE = re.compile(r"^\d+$")


def _sequence_from_folder(seq_dir: Path, seq_stem: str) -> dict | None:
    """Sequence resolve dict for the frames ``<seq_stem>.<frame>.<ext>`` of *seq_dir*.

    ``frame_pattern`` is the path with a printf ``%0Nd`` frame token; ``path`` stays a
    real first-frame file so callers that only read ``path`` still get a valid file.
    None when the folder holds no such frame.
    """
    prefix = seq_stem + "."
    frames: list[int] = []
    ext = ""
    pad_width = 0
    try:
        entries = list(seq_dir.iterdir())
    except OSError:
        return None
    for p in entries:
        if not p.is_file() or not p.name.startswith(prefix):
            continue
        frame_str, dot, ext_rest = p.name[len(prefix):].partition(".")
        if not dot or not _FRAME_RE.match(frame_str):
            continue
        frames.append(int(frame_str))
        ext = "." + ext_rest
        # Padding comes from the on-disk frame token width (e.g. 0001 → 4).
        pad_width = pad_width or len(frame_str)
    if not frames:
        return None

    frames.sort()
    frame_pattern = seq_dir / f"{seq_stem}.%0{pad_width}d{ext}"
    first_file = seq_dir / f"{seq_stem}.{frames[0]:0{pad_width}d}{ext}"
    return {
        "ok": True,
        "path": str(first_file),
        "ext": ext,
        "exists": True,
        "is_sequence": True,
        "first": frames[0],
        "last": frames[-1],
        "frame_pattern": str(frame_pattern),
    }


# ── path → token reverse lookup ───────────────────────────────────────────────

def path_to_tokens(project_path: Path, rel_parts: list[str]) -> dict[str, Any]:
    """Read the ADR 0097 template back from path segments relative to the project root.

    assets/{type}/{name}/{step}/{task}/{variant}/{version}/...
    shots/[{ep}/]{seq}/{shot}/{step}/{task}/{variant}/{version}/...
    Returns {type, name, ep, seq, shot, step, task, variant, version}, "" when absent.
    A file segment (with a dot) ends the walk; a reserved folder (usd/, work/) ends it
    before the step, so the asset's USD folder is never read as a step.
    """
    result = {k: "" for k in (*ENTITY_KEYS, "version")}
    parts = [p for p in rel_parts if p]
    folders: list[str] = []
    for p in parts:
        if "." in p:
            break
        folders.append(p.lower())
    if not folders:
        return result

    root, rest = folders[0], folders[1:]
    if root == ASSETS_DIR:
        entity_keys = ("type", "name")
    elif root == SHOTS_DIR:
        eps = (load_tokens(project_path) or {}).get("ep") or []
        entity_keys = ("ep", "seq", "shot") if rest and rest[0] in eps else ("seq", "shot")
    else:
        return result

    for key in entity_keys:
        if not rest or rest[0] in RESERVED_DIRS:
            return result
        result[key] = rest.pop(0)
    for key in ("step", "task", "variant", "version"):
        if not rest or rest[0] in RESERVED_DIRS - {LAST_LABEL}:
            break
        if key == "version":
            if rest[0] == LAST_LABEL or is_version_label(rest[0]):
                result[key] = rest[0]
            break
        if rest[0] == LAST_LABEL:
            break
        result[key] = rest.pop(0)
    return result
