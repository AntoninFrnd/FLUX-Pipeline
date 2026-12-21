"""Template "presets" library of a project, stored in <project>/template/.

A preset is a reusable model file the team links once and drops anywhere in the folder manager. The registry is
<project>/template/presets.json:

  {"presets": [{"id": "preset_1", "name": "layout_base", "file": "layout_base.hip", "task": "rig", "soft": "maya"},
               {"id": "preset_2", "name": "preset 2", "file": null, "task": null, "soft": null}]}

task = a step token (or the sentinel default / seq / shot / env / fx) the preset is assigned to; soft = the target
software key (maya, houdini...). Both may be null, and several presets may share the same (task, soft).
Every function returns {"ok": True, ...} or {"ok": False, "error": "..."}: atomic JSON writes, robust to a missing
or corrupt registry (start empty, never raise).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import cast

from flux_runtime.logs import get_logger

from flux_folders.core.ports import JsonObject

log = get_logger(__name__)

TEMPLATE_SUBDIR = "template"
PRESETS_FILENAME = "presets.json"
_PRESET_ID = re.compile(r"preset_(\d+)$")


def list_presets(project_path: Path) -> list[JsonObject]:
    """The ordered preset list ([{id, name, file, task, soft}, ...])."""
    return _load(project_path)


def add_preset_slot(project_path: Path, name: str | None = None) -> JsonObject:
    """Append an empty preset slot. Default name 'preset N'."""
    presets = _load(project_path)
    label = (name or "").strip() or f"preset {len(presets) + 1}"
    presets.append({"id": _next_id(presets), "name": label, "file": None, "task": None, "soft": None})
    if not _save(project_path, presets):
        return _failure("could not write presets.json")
    return {"ok": True, "preset": presets[-1], "presets": presets}


def prepare_new_scene(project_path: Path, preset_id: str) -> JsonObject:
    """Copy the preset's linked scene into a fresh temp dir; return that copy's path.

    Non-destructive "New Scene": the DCC opens this throwaway copy, never the shared template in
    <project>/template/, so saving over it can't corrupt the preset. Each call gets its own temp dir, so the original
    filename (and its compound extension, e.g. .bgeo.sc) is kept for a clean DCC title with zero collisions.
    """
    presets = _load(project_path)
    preset = _find(presets, preset_id)
    if preset is None:
        return _failure(f"unknown preset {preset_id}")
    source = _linked_file(project_path, preset)
    if isinstance(source, str):
        return _failure(source)

    try:
        destination = Path(tempfile.mkdtemp(prefix="flux_newscene_")) / source.name
        shutil.copy2(source, destination)
    except OSError as exc:
        return _failure(f"temp copy failed: {exc}")
    log.info("Prepared New Scene copy: %s -> %s", source, destination)
    return {"ok": True, "path": str(destination), "name": source.name}


def set_preset_meta(project_path: Path, preset_id: str, task: str = "", soft: str = "") -> JsonObject:
    """Assign the preset's TASK token (or DEFAULT) and target SOFT; an empty string clears the field to null."""
    presets = _load(project_path)
    preset = _find(presets, preset_id)
    if preset is None:
        return _failure(f"unknown preset {preset_id}")
    preset["task"] = (task or "").strip() or None
    preset["soft"] = (soft or "").strip() or None
    return _saved(project_path, presets, preset)


def rename_preset(project_path: Path, preset_id: str, new_name: str) -> JsonObject:
    """Give the preset a new display name."""
    presets = _load(project_path)
    preset = _find(presets, preset_id)
    if preset is None:
        return _failure(f"unknown preset {preset_id}")
    label = (new_name or "").strip()
    if not label:
        return _failure("empty name")
    preset["name"] = label
    return _saved(project_path, presets, preset)


def link_preset(project_path: Path, preset_id: str, src_file: Path) -> JsonObject:
    """Copy *src_file* into template/ and set the slot's `file` (overwrites this slot's own previous copy)."""
    source = Path(src_file)
    if not source.is_file():
        return _failure(f"source file not found: {source}")
    presets = _load(project_path)
    preset = _find(presets, preset_id)
    if preset is None:
        return _failure(f"unknown preset {preset_id}")

    template_dir = project_path / TEMPLATE_SUBDIR
    template_dir.mkdir(parents=True, exist_ok=True)
    destination = template_dir / source.name
    try:
        # Only dedupe against OTHER presets' files, not our own previous copy.
        if destination.exists() and preset.get("file") != source.name:
            destination = template_dir / _dedupe_name(template_dir, source.name)
        shutil.copy2(source, destination)
    except OSError as exc:
        return _failure(f"copy failed: {exc}")

    preset["file"] = destination.name
    return _saved(project_path, presets, preset)


def unlink_preset(project_path: Path, preset_id: str, delete_file: bool = False) -> JsonObject:
    """Clear the slot's `file` (keeps the template/ copy unless *delete_file* and no other preset uses it)."""
    presets = _load(project_path)
    preset = _find(presets, preset_id)
    if preset is None:
        return _failure(f"unknown preset {preset_id}")
    old = preset.get("file")
    preset["file"] = None

    shared = any(other.get("file") == old for other in presets if other is not preset)
    if delete_file and old and not shared:
        try:
            (project_path / TEMPLATE_SUBDIR / str(old)).unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Could not delete template file %s: %s", old, exc)
    return _saved(project_path, presets, preset)


def remove_preset_slot(project_path: Path, preset_id: str) -> JsonObject:
    """Remove the slot from the registry (keeps any template/ file)."""
    presets = _load(project_path)
    if _find(presets, preset_id) is None:
        return _failure(f"unknown preset {preset_id}")
    remaining = [preset for preset in presets if preset.get("id") != preset_id]
    if not _save(project_path, remaining):
        return _failure("could not write presets.json")
    return {"ok": True, "presets": remaining}


def drop_preset(project_path: Path, preset_id: str, dest_subpath: str) -> JsonObject:
    """Copy the preset's linked file into <project>/<dest_subpath>/ (deduped); the destination must stay inside the
    project."""
    presets = _load(project_path)
    preset = _find(presets, preset_id)
    if preset is None:
        return _failure(f"unknown preset {preset_id}")
    source = _linked_file(project_path, preset)
    if isinstance(source, str):
        return _failure(source)

    rel = (dest_subpath or "").replace("\\", "/").strip("/")
    destination_dir = (project_path / rel).resolve() if rel else project_path.resolve()
    if not destination_dir.is_relative_to(project_path.resolve()):
        return _failure("destination outside project")
    if not destination_dir.is_dir():
        return _failure(f"destination folder not found: {rel}")

    out_name = _dedupe_name(destination_dir, source.name)
    try:
        shutil.copy2(source, destination_dir / out_name)
    except OSError as exc:
        return _failure(f"copy failed: {exc}")
    log.info("Preset %s dropped -> %s", preset_id, destination_dir / out_name)
    return {"ok": True, "name": out_name, "path": str(destination_dir / out_name)}


def _registry_path(project_path: Path) -> Path:
    return project_path / TEMPLATE_SUBDIR / PRESETS_FILENAME


def _load(project_path: Path) -> list[JsonObject]:
    """The preset list; a missing or corrupt registry gives an empty list."""
    registry = _registry_path(project_path)
    if not registry.is_file():
        return []
    try:
        data: object = json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("presets.json unreadable for %s (%s); starting empty.", project_path.name, exc)
        return []

    raw: object = cast("JsonObject", data).get("presets", []) if isinstance(data, dict) else []
    if not isinstance(raw, list):
        return []
    presets = [cast("JsonObject", item) for item in cast("list[object]", raw) if isinstance(item, dict)]
    # Older registries have no task / soft: every returned preset carries the full shape.
    for preset in presets:
        preset.setdefault("task", None)
        preset.setdefault("soft", None)
    return presets


def _save(project_path: Path, presets: list[JsonObject]) -> bool:
    """Atomically write the registry; False on failure."""
    registry = _registry_path(project_path)
    try:
        registry.parent.mkdir(parents=True, exist_ok=True)
        temporary = registry.with_name(f".{registry.stem}.tmp{registry.suffix}")
        text = json.dumps({"presets": presets}, indent=2, ensure_ascii=False)
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, registry)
    except OSError as exc:
        log.warning("Could not write presets.json for %s: %s", project_path.name, exc)
        return False
    return True


def _saved(project_path: Path, presets: list[JsonObject], preset: JsonObject) -> JsonObject:
    if not _save(project_path, presets):
        return _failure("could not write presets.json")
    return {"ok": True, "preset": preset, "presets": presets}


def _failure(error: str) -> JsonObject:
    return {"ok": False, "error": error}


def _next_id(presets: list[JsonObject]) -> str:
    """A fresh preset_N id (max existing N + 1)."""
    highest = 0
    for preset in presets:
        match = _PRESET_ID.match(str(preset.get("id", "")))
        if match:
            highest = max(highest, int(match.group(1)))
    return f"preset_{highest + 1}"


def _find(presets: list[JsonObject], preset_id: str) -> JsonObject | None:
    return next((preset for preset in presets if preset.get("id") == preset_id), None)


def _linked_file(project_path: Path, preset: JsonObject) -> Path | str:
    """The template file the preset links, or the error to report."""
    name = preset.get("file")
    if not name:
        return "preset has no linked file"
    source = project_path / TEMPLATE_SUBDIR / str(name)
    if not source.is_file():
        return f"linked file missing: {name}"
    return source


def _dedupe_name(destination_dir: Path, filename: str) -> str:
    """*filename*, or a `_NNN`-suffixed variant when it already exists (compound extensions like bgeo.sc kept)."""
    if not (destination_dir / filename).exists():
        return filename
    base, dot, suffix = filename.partition(".")
    suffix = dot + suffix
    number = 1
    while (destination_dir / f"{base}_{number:03d}{suffix}").exists():
        number += 1
    return f"{base}_{number:03d}{suffix}"
