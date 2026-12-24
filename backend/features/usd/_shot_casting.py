"""Read the breakdown of a shot in the planning of the project: which assets, how many copies, which frames."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flux_naming import layout
from flux_naming.constants import DECOR_TYPE
from flux_usd import AssetCopy, Finding, Level

from features.production import api as production
from features.usd import _assembling as assembling


@dataclass(frozen=True)
class Casting:
    """What the breakdown says of a shot."""

    copies: tuple[AssetCopy, ...] = ()
    frame_range: tuple[float, float] | None = None
    uses_sequence: bool = True
    """False when the shot leaves the decor and the assets of its sequence."""
    findings: tuple[Finding, ...] = ()


@dataclass
class _CastAsset:
    asset_type: str
    count: int
    version: str = ""
    """The version asked by the breakdown."""


def read_casting(project: Path, sequence: str, shot: str, has_sequence_decor: bool) -> Casting:
    """The casting of the shot, its own assets added to those of the sequence.

    With *has_sequence_decor* the sequence has published its decor: the shot takes it from there, not from the casting.
    The same decor referenced by both would be merged with itself.
    """
    planning = production.load_production(project.name)
    sequence_entry = production.find_sequence(planning, sequence)
    if sequence_entry is None:
        return Casting()
    shot_entry = production.find_shot(planning, sequence_entry["id"], shot) or {}

    uses_sequence = bool(shot_entry.get("inherit_assets", True))
    cast: dict[str, _CastAsset] = {}
    if uses_sequence:
        cast = _cast_assets(planning, sequence_entry.get("assets") or [], with_decors=not has_sequence_decor)
    for name, asset in _cast_assets(planning, shot_entry.get("assets") or []).items():
        # Cast by both: the shot asks for a number of copies, not for that many more.
        asset.count = max(asset.count, cast[name].count if name in cast else 0)
        cast[name] = asset

    copies, missing = _copies(project, cast)
    findings = (*missing, *_ignored_versions(cast))
    return Casting(copies, _frame_range(shot_entry), uses_sequence, findings)


def _cast_assets(
    planning: Mapping[str, Any], links: Iterable[Mapping[str, Any]], *, with_decors: bool = True
) -> dict[str, _CastAsset]:
    cast: dict[str, _CastAsset] = {}
    for link in links:
        asset_type, name = _linked_asset(planning, link)
        if name and (with_decors or asset_type != DECOR_TYPE):
            count = max(1, int(link.get("count") or 1))
            cast[name] = _CastAsset(asset_type, count, str(link.get("version") or ""))
    return cast


def _linked_asset(planning: Mapping[str, Any], link: Mapping[str, Any]) -> tuple[str, str]:
    """Type and name of the asset of *link*: by its id, which follows a rename, else by the `type/name` of the link."""
    for asset in planning["assets"]:
        if asset.get("id") == link.get("id"):
            return asset["type"], asset["name"]
    asset_type, _, name = str(link.get("ref") or "").rpartition("/")
    return asset_type, name


def _copies(project: Path, cast: Mapping[str, _CastAsset]) -> tuple[tuple[AssetCopy, ...], tuple[Finding, ...]]:
    """The copies to build, and the problem of those that have no USD yet."""
    copies: list[AssetCopy] = []
    missing: list[Finding] = []
    for name, asset in sorted(cast.items()):
        file = layout.usd_entry_file(project, {"type": asset.asset_type, "name": name})
        is_decor = asset.asset_type == DECOR_TYPE
        # A decor is there once, under its own name.
        names = [name] if is_decor else [f"{name}{number:02d}" for number in range(1, asset.count + 1)]
        for copy in names:
            if file.is_file():
                copies.append(AssetCopy(copy, asset.asset_type, file, is_decor=is_decor))
            else:
                missing.append(assembling.not_assembled(copy, file))
    return tuple(copies), tuple(missing)


def _ignored_versions(cast: Mapping[str, _CastAsset]) -> Iterator[Finding]:
    """An assembled asset is one file that follows its departments: it has no version to freeze."""
    for name, asset in cast.items():
        if asset.version:
            message = (
                f"the breakdown asks for {asset.version}, an assembled asset has no version: the live one is shown"
            )
            yield Finding(Level.WARNING, "assetVersionIgnored", name, message)


def _frame_range(shot_entry: Mapping[str, Any]) -> tuple[float, float] | None:
    first, last = shot_entry.get("frame_start"), shot_entry.get("frame_end")
    if first is None or last is None or last < first:
        return None
    return float(first), float(last)
