"""What a decor is made of: copies of assets, and the layers that place them.

The files are chosen by the caller: a path to `live/` follows the live version, a path to `vNNN` stays on that one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class AssetCopy:
    """One copy of an asset or of a decor. It has no position: the dressing or the layout places it."""

    name: str
    """Name of its prim, with its number: `lamp01`."""
    asset_type: str
    """Name of the group it is sorted under: `prop`."""
    file: Path
    variants: Mapping[str, str] = field(default_factory=dict[str, str])
    """The choice of each variant set. A set left out keeps the default of the asset."""
    is_decor: bool = False
    """True for a decor made of other copies, False for a single asset."""


@dataclass(frozen=True)
class AssemblyPlan:
    """A decor to build."""

    name: str
    """Name of the root prim."""
    file_stem: str
    """Name of the file to open, without extension: the brick knows no naming rule."""
    fps: float
    copies: tuple[AssetCopy, ...]
    layers: tuple[Path, ...] = ()
    """Set dressing files, the strongest first. They write on `/<name>/<type>/<copy>`."""
    up_axis: str = "Y"
    meters_per_unit: float = 1.0

    def __post_init__(self) -> None:
        """Raise ValueError when a name cannot be a prim, or when two copies would be the same prim."""
        check_prim_names([self.name, *copy_names(self.copies)])
        check_unique((copy.asset_type, copy.name) for copy in self.copies)

    def prim_of(self, copy: AssetCopy) -> str:
        """The prim path of *copy* in the decor."""
        return f"/{self.name}/{copy.asset_type}/{copy.name}"


def read_assembly_plan(document: Mapping[str, Any], folder: Path) -> AssemblyPlan:
    """The plan written in a JSON *document*, its relative paths starting from *folder*.

    Raises ValueError when a key is missing or unknown.
    """
    try:
        files: dict[str, Any] = {
            "copies": read_copies(document["copies"], folder),
            "layers": tuple(folder / file for file in document.get("layers", ())),
        }
        return AssemblyPlan(**{**document, **files})
    except (KeyError, TypeError) as exc:
        raise ValueError(f"not an assembly plan: {exc}") from exc


def read_copies(documents: Iterable[Mapping[str, Any]], folder: Path) -> tuple[AssetCopy, ...]:
    """The copies written in JSON *documents*, their relative paths starting from *folder*."""
    return tuple(AssetCopy(**{**document, "file": folder / document["file"]}) for document in documents)


def copy_names(copies: Iterable[AssetCopy]) -> list[str]:
    """Every name that *copies* turn into a prim."""
    names: list[str] = []
    for copy in copies:
        names += (copy.asset_type, copy.name)
    return names


def check_prim_names(names: Iterable[str]) -> None:
    """Raise ValueError for the first name that USD refuses."""
    for name in names:
        if not (name.isascii() and name.isidentifier()):
            raise ValueError(f"not a valid prim name: {name!r}")


def check_unique(keys: Iterable[object]) -> None:
    """Raise ValueError when the same key comes twice: USD would merge both without a word."""
    seen: set[object] = set()
    for key in keys:
        if key in seen:
            raise ValueError(f"given twice: {key}")
        seen.add(key)
