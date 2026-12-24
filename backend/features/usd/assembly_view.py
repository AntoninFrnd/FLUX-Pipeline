"""What the assembled USD of an asset, a decor or a shot loads today, line by line, and how each compares to live.

Read only: nothing is assembled or changed here. The Assembly tab shows it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from core.publish_store import live_lock, live_pointer, publish_layout
from core.tokens_store import load_tokens
from flux_naming import layout
from flux_naming.constants import DECOR_TYPE, DEFAULT_VARIANT, LIVE_LABEL
from flux_naming.naming import FileTokens, format_version
from flux_naming.tokens import default_task

from features.usd._assembling import PublishLine
from features.usd._shot_casting import read_casting
from features.usd._shot_lines import SEQUENCE_DECOR, ShotLine, find_lines, find_unread
from features.usd.asset_assembly import assembly_state, dressing_line
from features.usd.asset_component import ComponentState, component_state
from features.usd.component_file import asset_tokens, shot_tokens
from features.usd.department_versions import STEPS, USD_FORMAT, department_line
from features.usd.shot_assembly import Choice, ShotState, shot_state

State = Literal["current", "outdated", "pinned", "chosen", "missing", "unused"]

_DRESSING = "dressing"


@dataclass(frozen=True)
class Problem:
    code: str
    message: str
    where: str = ""
    """The line or the copy it is about, empty for the whole file."""


@dataclass(frozen=True)
class Line:
    """What one task publishes for the assembled file, or for one element of it."""

    key: str
    department: str
    step: str
    task: str
    variant: str
    version: str | None
    """What the assembled file holds, None when it holds nothing of this line."""
    live: str | None
    newest: str | None
    state: State
    lock: live_pointer.LiveLock | None = None
    element: str = ""
    is_shared: bool = False
    """True for what the sequence publishes for all its shots."""
    choice: Choice | None = None
    """Set when somebody chose the version of this line, for a shot."""
    versions: list[str] = field(default_factory=list[str])
    """The versions that can be chosen for a shot, the newest first."""


@dataclass(frozen=True)
class AssemblyView:
    files: list[str] = field(default_factory=list[str])
    waiting: list[Problem] = field(default_factory=list[Problem])
    lines: list[Line] = field(default_factory=list[Line])
    assets: dict[str, int] = field(default_factory=dict[str, int])
    """How many copies of each asset are in a decor or in a shot."""


def view_asset(project: Path, name: str) -> AssemblyView:
    """The asset or the decor *name*. ValueError when the project does not know it."""
    asset = asset_tokens(project, name)
    if asset["type"] == DECOR_TYPE:
        return _view_decor(project, asset)

    held = component_state(project, name)
    lines: list[Line] = []
    for department in STEPS:
        line = _asset_line(project, asset, department, held)
        if line is not None:
            lines.append(line)
    waiting = [_problem(text) for text in held.waiting] if held else []
    return AssemblyView(_files(project, asset), waiting, lines)


def view_shot(project: Path, sequence: str, shot: str) -> AssemblyView:
    """Everything published for the shot, loaded or not. ValueError when the project does not know it."""
    tokens = shot_tokens(project, sequence, shot)
    held = shot_state(project, sequence, shot)
    published = find_lines(project, tokens)

    waiting = [Problem(finding.code, finding.message, finding.where) for finding in find_unread(project, tokens)]
    if held is None:
        waiting.insert(0, Problem("notAssembled", "the shot is not assembled yet"))
    else:
        waiting += _problems(held.waiting)
    casting = read_casting(project, sequence, shot, SEQUENCE_DECOR in published)
    # `<type>/<name>/usd/asset_<name>.usda`
    assets = _count([copy.file.parents[1].name for copy in casting.copies])
    lines = [_shot_line(key, line, held) for key, line in published.items()]
    return AssemblyView(_files(project, tokens), waiting, lines, assets)


def _view_decor(project: Path, decor: FileTokens) -> AssemblyView:
    held = assembly_state(project, decor["name"])
    line = _dressing(dressing_line(project, decor["name"]), held.versions if held else {}, held.waiting if held else {})
    return AssemblyView(
        _files(project, decor),
        _problems(held.waiting) if held else [],
        [line] if line else [],
        _count([copy.asset for copy in held.copies]) if held else {},
    )


# ── Lines ──────────────────────────────────────────────────────────────────────


def _asset_line(project: Path, asset: FileTokens, department: str, held: ComponentState | None) -> Line | None:
    step = STEPS[department]
    task = default_task(load_tokens(project), step)
    folder, base = department_line(project, asset, department)

    published = live_lock.read_state(folder, base)
    live = publish_layout.live_version_label(folder, base, USD_FORMAT) if published else None
    version = _loaded_version(department, held, live)
    if live is None and version is None:
        return None

    newest = published.newest if published else None
    lock = published.lock if published else None
    state = _state(version, live, lock)
    return Line(department, department, step, task, DEFAULT_VARIANT, version, live, newest, state, lock)


def _loaded_version(department: str, held: ComponentState | None, live: str | None) -> str | None:
    if held is None or department not in held.versions:
        return None
    # A component that waits points at its recorded versions; otherwise it loads `live/`, wherever that is now.
    return held.versions[department] if held.waiting else live


def _dressing(line: PublishLine, versions: Mapping[str, str], waiting: Mapping[str, str]) -> Line | None:
    live = line.live()
    if live is None:
        return None
    version = versions.get(_DRESSING) if _DRESSING in waiting else live.version
    if _DRESSING not in versions:
        version = None
    lock = live_pointer.read_lock(line.folder)
    newest = _versions(line)[0]
    state = _state(version, live.version, lock)
    return Line(_DRESSING, _DRESSING, "", "", "", version, live.version, newest, state, lock)


def _shot_line(key: str, line: ShotLine, held: ShotState | None) -> Line:
    published = line.publishes.live()
    live = published.version if published else None
    lock = live_pointer.read_lock(line.publishes.folder)
    choice = held.chosen.get(key) if held else None
    versions = _versions(line.publishes)

    version = None
    if held and key in held.versions:
        # A line that waits is kept on the version it had, like one that somebody chose.
        follows_live = key not in held.waiting and (choice is None or choice.version == LIVE_LABEL)
        version = live if follows_live else held.versions[key]
    state = _state(version, live, lock)
    if version is not None and choice and choice.version == version:
        state = "chosen"
    elif held and version is None and key not in held.waiting and _may_be_left_out(line):
        state = "unused"

    step, task, variant = ("sequence", "", "") if line.is_shared else key.split("/")[:3]
    return Line(
        key=key,
        department=line.department,
        step=step,
        task=task,
        variant=variant,
        version=version,
        live=live,
        newest=versions[0] if versions else live,
        state=state,
        lock=lock,
        element=line.publishes.element,
        is_shared=line.is_shared,
        choice=choice,
        versions=versions,
    )


def _may_be_left_out(line: ShotLine) -> bool:
    """True for a test beside `main`, an older task of an animated element, or a sequence filmed elsewhere."""
    return line.is_shared or line.replaces_others or not line.is_main


def _versions(line: PublishLine) -> list[str]:
    versions: list[str] = []
    for number, _folder in publish_layout.version_dirs(line.folder):
        label = format_version(number)
        if line.at(label) is not None:
            versions.append(label)
    return sorted(versions, reverse=True)


def _state(version: str | None, live: str | None, lock: live_pointer.LiveLock | None) -> State:
    if version is None:
        return "missing"
    if version != live:
        return "outdated"
    return "pinned" if lock else "current"


# ── The rest of the file ───────────────────────────────────────────────────────


def _files(project: Path, entity: FileTokens) -> list[str]:
    """The assembled file first, then the ones it is made of."""
    entry = layout.usd_entry_file(project, entity)
    if not entry.is_file():
        return []
    others = [str(file) for file in sorted(entry.parent.glob("*.usda")) if file != entry]
    return [str(entry), *others]


def _problems(waiting: Mapping[str, str]) -> list[Problem]:
    return [_problem(text, where) for where, text in waiting.items()]


def _problem(text: str, where: str = "") -> Problem:
    """*text* is `code: message`, as the assembled files keep it."""
    code, _, message = text.partition(": ")
    return Problem(code, message or text, where)


def _count(names: list[str]) -> dict[str, int]:
    return {name: names.count(name) for name in sorted(set(names))}
