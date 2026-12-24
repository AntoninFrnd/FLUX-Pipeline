"""What the assembled USD of an asset or a shot loads today, element by element, and how each compares to live.

Read only: nothing is assembled or changed here. The Assembly tab of Production shows it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from core.publish_store import live_lock, live_pointer, publish_layout
from core.tokens_store import load_tokens
from flux_naming import layout
from flux_naming.constants import DEFAULT_VARIANT, PRODUCT_COMPONENT
from flux_naming.naming import build_filename, get_base_name, project_token
from flux_naming.tokens import default_task, type_of_name

from features.usd.asset_component import MAIN_ASSEMBLY, USD_FORMAT, ComponentState, component_state

# The step where each department of the asset publishes, in the order the tab lists them.
_STEPS = {"geometry": "geo", "rig": "rig", "groom": "groom", "look": "shading"}

SHOT_NOT_ASSEMBLED = "notAssembled: the shot is not assembled yet"

State = Literal["current", "outdated", "pinned", "missing"]


@dataclass(frozen=True)
class Line:
    """One department of the assembled file."""

    department: str
    step: str
    task: str
    variant: str
    version: str | None
    """What the assembled file holds, None when it holds nothing of this department."""
    live: str | None
    newest: str | None
    state: State
    lock: live_pointer.LiveLock | None


@dataclass(frozen=True)
class AssemblyView:
    files: list[str] = field(default_factory=list[str])
    waiting: list[str] = field(default_factory=list[str])
    lines: list[Line] = field(default_factory=list[Line])


def view_asset(project: Path, name: str) -> AssemblyView:
    """The departments that have published or are loaded. ValueError when the project does not know the asset."""
    held = component_state(project, name)
    lines: list[Line] = []
    for department in _STEPS:
        line = _line(project, name, department, held)
        if line is not None:
            lines.append(line)
    files = _component_files(project, name)
    return AssemblyView(files, held.waiting if held else [], lines)


def view_shot() -> AssemblyView:
    """A shot has no assembled file yet."""
    return AssemblyView(waiting=[SHOT_NOT_ASSEMBLED])


def _line(project: Path, name: str, department: str, held: ComponentState | None) -> Line | None:
    step = _STEPS[department]
    tokens = load_tokens(project)
    slots = {"project": project_token(project), "type": type_of_name(tokens, name) or "", "name": name}
    slots.update(step=step, task=default_task(tokens, step), variant=DEFAULT_VARIANT)
    folder = layout.variant_dir(project, slots)
    base = get_base_name(build_filename(slots))

    published = live_lock.read_state(folder, base)
    live = publish_layout.live_version_label(folder, base, USD_FORMAT) if published else None
    version = _loaded_version(department, held, live)
    if live is None and version is None:
        return None

    newest = published.newest if published else None
    lock = published.lock if published else None
    return Line(
        department, step, slots["task"], DEFAULT_VARIANT, version, live, newest, _state(version, live, lock), lock
    )


def _component_files(project: Path, name: str) -> list[str]:
    asset = {"type": type_of_name(load_tokens(project), name) or "", "name": name}
    folder = layout.product_dir(project, asset, PRODUCT_COMPONENT) / MAIN_ASSEMBLY
    return sorted(str(file) for file in folder.glob("*.usda"))


def _loaded_version(department: str, held: ComponentState | None, live: str | None) -> str | None:
    if held is None or department not in held.versions:
        return None
    # A component that waits points at its recorded versions; otherwise it loads `live/`, wherever that is now.
    return held.versions[department] if held.waiting else live


def _state(version: str | None, live: str | None, lock: live_pointer.LiveLock | None) -> State:
    if version is None:
        return "missing"
    if version != live:
        return "outdated"
    return "pinned" if lock else "current"
