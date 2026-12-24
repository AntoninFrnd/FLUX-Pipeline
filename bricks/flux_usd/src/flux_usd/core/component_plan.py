"""What to assemble in one component: the assembled asset, `main` or another named assembly of it.

An assembly is only a choice of files. The path of a `live/` pointer follows the work of the department, the path of a
version freezes it: a test look is another path here, not another kind of component.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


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
    use_now: bool = False
    """Build although the departments do not fit together, to see a new model before the rig is redone. The caller keeps
    who asked and why."""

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
        use_now=document.get("use_now") is True,
    )
