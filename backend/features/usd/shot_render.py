"""Decide how a shot is rendered, and write it as USD: the settings, the AOVs, and where the images go.

The project, the sequence and the shot each keep only what they change, with who and why, in the
`customLayerData.flux` of their own render file. The one of the shot also holds the result, as standard USD render
prims: Houdini and `husk` read it without FLUX.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from core.project_setup import setup_dir
from core.publish_store.live_pointer import utc_now
from core.publish_store.publish_layout import version_dirs
from core.tokens_store import load_tokens
from flux_naming import layout
from flux_naming.constants import DEFAULT_VARIANT
from flux_naming.naming import (
    FileTokens,
    build_filename,
    format_version,
    project_token,
)
from flux_naming.tokens import default_task, ep_of_seq
from flux_usd import (
    BuildReport,
    RenderChanges,
    RenderChoices,
    RenderPlan,
    build_render,
    merge_levels,
    read_render_changes,
)

from features.folder_manager import api as folder_manager
from features.usd import _assembling as assembling
from features.usd._shot_lines import PRODUCT_RENDER, find_shot_file, render_file, shot_tokens
from features.usd.shot_assembly import assemble_shot

_RENDER_STEP = "render"

# `aov/albedo` is an AOV, any other key is a setting: `samples`.
_AOV_PREFIX = "aov/"


@dataclass(frozen=True)
class Change:
    """A value that somebody gave at one level."""

    value: Any
    """The value of a setting. For an AOV: False to turn it off, True to take it back, or its description."""
    by: str
    reason: str
    at: str
    """ISO UTC."""


_Changes = dict[str, Change]


@dataclass(frozen=True)
class RenderState:
    """What each level changes, and what is rendered in the end."""

    project: _Changes
    sequence: _Changes
    shot: _Changes
    choices: RenderChoices


def assemble_shot_to_render(project: Path, sequence: str, shot: str) -> tuple[BuildReport, BuildReport]:
    """Assemble the shot, then its render settings, which name its camera: the report of each.

    A shot without a camera has no render settings yet, and the second report says so. Raises like both.
    """
    built = assemble_shot(project, sequence, shot)
    if not find_shot_file(project, sequence, shot).is_file():
        return built, BuildReport([], [])

    had_settings = render_file(project, shot_tokens(project, sequence, shot)).is_file()
    render = assemble_render(project, sequence, shot)
    if render.files and not had_settings:
        # The shot stacks the file, and could not before there was one.
        built = assemble_shot(project, sequence, shot)
    return built, render


def assemble_render(project: Path, sequence: str, shot: str) -> BuildReport:
    """Write the render settings of the shot again, the images going to the next free version.

    To call before each render: it is what takes in a change of the project or of the sequence. No file means that
    nothing changed on disk. Raises ValueError when the project does not know the shot, UsdFileError when a file cannot
    be written or when the changes of a level cannot be read.
    """
    return _assemble(project, shot_tokens(project, sequence, shot), lambda changes: changes)


def choose_render_value(
    project: Path, key: str, value: object, *, by: str, reason: str, sequence: str = "", shot: str = ""
) -> BuildReport:
    """Give *value* to a setting (`samples`) or to an AOV (`aov/albedo`), and write the level it is given at.

    That level is the project, the *sequence*, or its *shot*, which is then assembled: when no file is written, nothing
    was chosen. The shots below another level take the change in at their next `assemble_render`. Raises like
    `assemble_render`, and ValueError for a key or a value that makes no sense.
    """
    change = Change(value, by, reason, utc_now())
    return _change_level(project, sequence, shot, lambda changes: {**changes, key: change})


def release_render_value(project: Path, key: str, *, sequence: str = "", shot: str = "") -> BuildReport:
    """Let the levels before decide *key* again. Raises like `assemble_render`."""

    def release(changes: _Changes) -> _Changes:
        return {name: change for name, change in changes.items() if name != key}

    return _change_level(project, sequence, shot, release)


def render_state(project: Path, sequence: str = "", shot: str = "") -> RenderState:
    """What each level changes down to the one asked for, and the result. Raises like `assemble_render`."""
    levels = _read_levels(_level_files(project, _entity_tokens(project, sequence, shot)))
    choices = merge_levels(_brick_levels(project, levels))
    of_project, of_sequence, of_shot = [*levels, {}, {}][:3]
    return RenderState(of_project, of_sequence, of_shot, choices)


# ── Where things are ───────────────────────────────────────────────────────────


def _level_files(project: Path, entity: FileTokens) -> list[Path]:
    """The render file of the project, then of the sequence and of the shot that *entity* names."""
    files = [setup_dir(project) / PRODUCT_RENDER / f"{PRODUCT_RENDER}.usda"]
    if "seq" in entity:
        files.append(render_file(project, {key: value for key, value in entity.items() if key != "shot"}))
    if "shot" in entity:
        files.append(render_file(project, entity))
    return files


def _entity_tokens(project: Path, sequence: str, shot: str) -> FileTokens:
    """The name slots of a shot, of a sequence without *shot*, none for the project itself."""
    if shot:
        return shot_tokens(project, sequence, shot)
    if not sequence:
        return {}
    tokens = load_tokens(project)
    if sequence not in tokens["seq"]:
        raise ValueError(f"unknown sequence in {project.name}: {sequence}")
    return {"project": project_token(project), "ep": ep_of_seq(tokens, sequence), "seq": sequence}


def _output(project: Path, shot: FileTokens) -> str:
    """Where the images go, from the root of the project: `$JOB/shots/010/0020/render/.../v003/....$F4.exr`."""
    task = default_task(load_tokens(project), _RENDER_STEP, is_shot=True)
    slots = {**shot, "is_shot": True, "step": _RENDER_STEP, "task": task, "variant": DEFAULT_VARIANT}
    versions = version_dirs(layout.variant_dir(project, slots))
    slots["version"] = format_version(versions[-1][0] + 1 if versions else 1)
    folder = layout.version_dir(project, slots)
    return f"$JOB/{layout.rel_posix(project, folder)}/{build_filename(slots)}.$F4.exr"


# ── Levels ─────────────────────────────────────────────────────────────────────


def _read_levels(files: list[Path]) -> list[_Changes]:
    return [_read_changes(file) for file in files]


def _brick_levels(project: Path, levels: list[_Changes]) -> tuple[RenderChanges, ...]:
    """The levels as the brick takes them, over the resolution that the project already has in its settings."""
    config = folder_manager.read_project_config(project) or {}
    resolution = config.get("resolution")
    settings = {"resolution": resolution} if resolution else {}
    return (read_render_changes({"settings": settings}), *map(_brick_changes, levels))


def _brick_changes(changes: Mapping[str, Change]) -> RenderChanges:
    settings: dict[str, Any] = {}
    aovs: dict[str, Any] = {}
    for key, change in changes.items():
        if key.startswith(_AOV_PREFIX):
            aovs[key.removeprefix(_AOV_PREFIX)] = change.value
        else:
            settings[key] = change.value
    return read_render_changes({"settings": settings, "aovs": aovs})


# ── Build ──────────────────────────────────────────────────────────────────────


def _change_level(project: Path, sequence: str, shot: str, choose: Callable[[_Changes], _Changes]) -> BuildReport:
    entity = _entity_tokens(project, sequence, shot)
    if shot:
        return _assemble(project, entity, choose)

    files = _level_files(project, entity)

    def build(levels: list[_Changes], staging: Path) -> BuildReport:
        # Refused here, at the level that asks for it, and not later in every shot below.
        merge_levels(_brick_levels(project, levels))
        # No render prim: only the file of the shot is stacked, where nothing stronger than the settings can be.
        notes_only = staging / files[-1].name
        notes_only.write_text("#usda 1.0\n", encoding="utf-8")
        return BuildReport([str(notes_only)], [])

    return _write_level(files, choose, build)


def _assemble(project: Path, shot: FileTokens, choose: Callable[[_Changes], _Changes]) -> BuildReport:
    files = _level_files(project, shot)

    def build(levels: list[_Changes], staging: Path) -> BuildReport:
        plan = RenderPlan(
            file_stem=files[-1].stem,
            shot=layout.usd_entry_file(project, shot),
            output=_output(project, shot),
            levels=_brick_levels(project, levels),
        )
        return build_render(plan, staging)

    return _write_level(files, choose, build)


def _write_level(
    files: list[Path], choose: Callable[[_Changes], _Changes], build: Callable[[list[_Changes], Path], BuildReport]
) -> BuildReport:
    """Write the last of *files* with its changes passed through *choose*, until no level moved during the build."""
    entry = files[-1]
    while True:
        levels = _read_levels(files)
        changes = choose(levels[-1])

        with assembling.staging_folder(entry) as staging:
            report = build([*levels[:-1], changes], staging)
            if not report.files:
                return report
            _write_changes(Path(report.files[0]), changes)

            def is_current(levels: list[_Changes] = levels) -> bool:
                return _read_levels(files) == levels

            written = assembling.put_in_place(report.files, entry, is_current)
        if written is not None:
            return BuildReport(written, report.findings)


# ── State ──────────────────────────────────────────────────────────────────────


def _write_changes(file: Path, changes: _Changes) -> None:
    notes: dict[str, dict[str, str]] = {}
    for key, change in changes.items():
        # As JSON: USD keeps no plain list, and a file that holds one cannot be read again.
        notes[key] = {**asdict(change), "value": json.dumps(change.value)}
    assembling.write_notes(file, {"changes": notes})


def _read_changes(file: Path) -> _Changes:
    notes = assembling.read_notes(file)
    if notes is None:
        return {}
    changes: _Changes = {}
    for key, change in notes["changes"].items():
        changes[key] = Change(**{**change, "value": json.loads(change["value"])})
    return changes
