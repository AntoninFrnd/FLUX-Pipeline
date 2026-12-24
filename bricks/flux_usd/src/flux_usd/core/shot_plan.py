"""What a shot is made of: its casting, and the published layers of each department.

`SHOT_ORDER` is the only place that says which department wins over which. A department layer is sublayered as it is, so
that its opinions keep that place: its prims must already have the paths they have in the shot.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Any

from flux_usd.core.assembly_plan import AssetCopy, check_prim_names, check_unique, copy_names, read_copies


class Content(Enum):
    """What a department brings to the shot."""

    LAYERS = auto()
    """Files about the whole shot."""
    REPLACING_ELEMENTS = auto()
    """One file per element: a more advanced task replaces the one before, their values must not mix."""
    ADDED_ELEMENTS = auto()
    """Files per element that add up: the cloth and the groom of one character."""
    CASTING = auto()
    """Generated from the copies of the plan."""
    SHARED = auto()
    """What the sequence publishes for all its shots, layers and elements, under everything that the shot has."""


# The strongest first.
SHOT_ORDER: Mapping[str, Content] = {
    "render": Content.LAYERS,
    "lighting": Content.LAYERS,
    "overrides": Content.LAYERS,
    "cullLod": Content.LAYERS,
    "fx": Content.ADDED_ELEMENTS,
    "simulation": Content.ADDED_ELEMENTS,
    "crowd": Content.LAYERS,
    "animation": Content.REPLACING_ELEMENTS,
    "camera": Content.LAYERS,
    "layout": Content.LAYERS,
    "lod": Content.LAYERS,
    "casting": Content.CASTING,
    # Its elements, its light, then its decor.
    "sequence": Content.SHARED,
}


@dataclass(frozen=True)
class Element:
    """The file of one character, prop or effect."""

    prim: str
    """Its path in the shot: `/assets/char/hero01`."""
    file: Path
    """One file, which other elements may share, or one per image when its name holds the image number as `####`:
    `frames/smoke01.####.usd`."""


@dataclass(frozen=True)
class ShotPlan:
    """A shot to build."""

    file_stem: str
    """Name of the file to open, without extension: the brick knows no naming rule."""
    fps: float
    frame_range: tuple[float, float]
    """First and last frame of the cut, without the handles."""
    copies: tuple[AssetCopy, ...] = ()
    layers: Mapping[str, tuple[Path, ...]] = field(default_factory=dict[str, tuple[Path, ...]])
    """Files of each department about the whole shot, the strongest first."""
    elements: Mapping[str, tuple[Element, ...]] = field(default_factory=dict[str, tuple[Element, ...]])
    """Files of each department that works element by element, the strongest first."""
    removed: tuple[str, ...] = ()
    """Prims of the sequence that this shot turns off: `/sets/street`."""
    up_axis: str = "Y"
    meters_per_unit: float = 1.0

    def __post_init__(self) -> None:
        """Raise ValueError when a name cannot be a prim, comes twice, or when a department cannot take its files."""
        check_prim_names(copy_names(self.copies))
        # Whatever the type: the name alone tells which element a published file is about.
        check_unique(copy.name for copy in self.copies)

        for department in self.layers:
            _check_content(department, {Content.LAYERS, Content.SHARED})
        for department, elements in self.elements.items():
            _check_content(department, {Content.REPLACING_ELEMENTS, Content.ADDED_ELEMENTS, Content.SHARED})
            if SHOT_ORDER[department] is Content.REPLACING_ELEMENTS:
                check_unique(element.prim for element in elements)

    def prim_of(self, copy: AssetCopy) -> str:
        """The prim path of *copy* in the shot."""
        return f"/sets/{copy.name}" if copy.is_decor else f"/assets/{copy.asset_type}/{copy.name}"


def read_shot_plan(document: Mapping[str, Any], folder: Path) -> ShotPlan:
    """The plan written in a JSON *document*, its relative paths starting from *folder*.

    Raises ValueError when a key is missing or unknown.
    """
    try:
        first, last = document["frame_range"]
        values: dict[str, Any] = {
            "frame_range": (first, last),
            "copies": read_copies(document.get("copies", ()), folder),
            "layers": _read_layers(document.get("layers", {}), folder),
            "elements": _read_elements(document.get("elements", {}), folder),
            "removed": tuple(document.get("removed", ())),
        }
        return ShotPlan(**{**document, **values})
    except (KeyError, TypeError) as exc:
        raise ValueError(f"not a shot plan: {exc}") from exc


def _read_layers(document: Mapping[str, list[str]], folder: Path) -> dict[str, tuple[Path, ...]]:
    layers: dict[str, tuple[Path, ...]] = {}
    for department, files in document.items():
        layers[department] = tuple(folder / file for file in files)
    return layers


def _read_elements(document: Mapping[str, list[dict[str, str]]], folder: Path) -> dict[str, tuple[Element, ...]]:
    elements: dict[str, tuple[Element, ...]] = {}
    for department, items in document.items():
        elements[department] = tuple(Element(item["prim"], folder / item["file"]) for item in items)
    return elements


def _check_content(department: str, accepted: set[Content]) -> None:
    if SHOT_ORDER.get(department) not in accepted:
        raise ValueError(f"the shot takes no such files from {department!r}")
