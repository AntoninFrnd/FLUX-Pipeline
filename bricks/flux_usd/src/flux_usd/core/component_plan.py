"""What to assemble in one component: the assembled asset, `main` or another named assembly of it.

An assembly is only a choice of files. The path of a `live/` pointer follows the work of the department, the path of a
version freezes it: a test look is another path here, not another kind of component.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

# What a department can be made on.
_SOURCES = frozenset({"geometry", "rig"})
_MADE_ON_ANOTHER = frozenset({"groom", "look", "rig"})


@dataclass(frozen=True)
class ComponentPlan:
    """The published file of each department, None when it has not published yet."""

    name: str
    """Name of the asset, which is the root prim of every department file."""
    file_stem: str
    """Name of the file to open, without extension: the brick knows no naming rule."""
    geometry: Path
    """The retopo when there is one, the model otherwise. Never both: a part of the model would show through."""
    rig: Path | None = None
    groom: Path | None = None
    look: Path | None = None
    made_on: Mapping[str, Mapping[str, Path]] = field(default_factory=dict[str, Mapping[str, Path]])
    """The published files each department was made on, `{"rig": {"geometry": ...}}`: a version, never `live/`, which
    has moved since. A department left out is not compared, and the report says so."""
    use_now: bool = False
    """Build although the departments do not fit together, to see a new model before the rig is redone. The caller keeps
    who asked and why."""
    retired: Mapping[str, Collection[str]] = field(default_factory=dict[str, Collection[str]])
    """The variants to retire on top of those that the departments marked, `{"model": ["damaged"]}`."""

    @property
    def departments(self) -> dict[str, Path]:
        """The file of each department that has published, the strongest first."""
        stack = {"look": self.look, "groom": self.groom, "rig": self.rig, "geometry": self.geometry}
        return {department: file for department, file in stack.items() if file is not None}


def read_component_plan(document: Mapping[str, object], folder: Path) -> ComponentPlan:
    """The plan written in a JSON *document*, its relative paths starting from *folder*.

    Raises ValueError when a key is missing or unknown.
    """
    unknown = document.keys() - ComponentPlan.__dataclass_fields__.keys()
    if unknown:
        raise ValueError(f"unknown keys in the component plan: {sorted(unknown)}")
    for key in ("name", "file_stem", "geometry"):
        if not document.get(key):
            raise ValueError(f"the component plan has no {key}")

    def file(department: str) -> Path | None:
        path = document.get(department)
        return folder / str(path) if path else None

    return ComponentPlan(
        name=str(document["name"]),
        file_stem=str(document["file_stem"]),
        geometry=folder / str(document["geometry"]),
        rig=file("rig"),
        groom=file("groom"),
        look=file("look"),
        made_on=_read_made_on(document.get("made_on") or {}, folder),
        use_now=document.get("use_now") is True,
        retired=_read_retired(document.get("retired") or {}),
    )


def _read_retired(document: object) -> dict[str, list[str]]:
    if not isinstance(document, dict):
        raise ValueError(f"retired holds {document!r}, expected an object")
    retired: dict[str, list[str]] = {}
    for set_name, names in cast("dict[str, object]", document).items():
        if not isinstance(names, list):
            raise ValueError(f"retired {set_name} holds {names!r}, expected a list")
        retired[set_name] = [str(name) for name in cast("list[object]", names)]
    return retired


def _read_made_on(document: object, folder: Path) -> dict[str, dict[str, Path]]:
    made_on: dict[str, dict[str, Path]] = {}
    for department, sources in _entries(document, _MADE_ON_ANOTHER).items():
        files = _entries(sources, _SOURCES - {department})
        made_on[department] = {source: folder / str(path) for source, path in files.items()}
    return made_on


def _entries(document: object, allowed: frozenset[str]) -> dict[str, object]:
    if not isinstance(document, dict):
        raise ValueError(f"made_on holds {document!r}, expected an object")
    entries = cast("dict[str, object]", document)
    unknown = entries.keys() - allowed
    if unknown:
        raise ValueError(f"unknown keys in made_on: {sorted(unknown)}")
    return entries
