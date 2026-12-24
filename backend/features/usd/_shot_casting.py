"""Read the breakdown of a shot in the planning of the project: which assets, how many copies, which frames."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.tokens_store import shot_keys
from flux_naming import layout
from flux_naming.constants import DECOR_TYPE
from flux_usd import AssetCopy, Finding, Level

from features.production import api as production
from features.usd import _assembling as assembling
from features.usd._shot_lines import find_shot_file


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


@dataclass(frozen=True)
class _Breakdown:
    """What the planning says of a shot, before the files are looked for."""

    cast: dict[str, _CastAsset] = field(default_factory=dict[str, _CastAsset])
    frame_range: tuple[float, float] | None = None
    uses_sequence: bool = True


def read_casting(project: Path, sequence: str, shot: str, has_sequence_decor: bool) -> Casting:
    """The casting of the shot, its own assets added to those of the sequence.

    With *has_sequence_decor* the sequence has published its decor: the shot takes it from there, not from the casting.
    The same decor referenced by both would be merged with itself.
    """
    breakdown = _read_breakdown(production.load_production(project.name), sequence, shot, not has_sequence_decor)
    copies, missing = _copies(project, breakdown.cast)
    findings = (*missing, *_ignored_versions(breakdown.cast))
    return Casting(copies, breakdown.frame_range, breakdown.uses_sequence, findings)


def find_changed_shots(project: Path, before: dict[str, Any], after: dict[str, Any]) -> list[tuple[str, str]]:
    """Sequence and name of each shot that two versions of the planning do not build the same.

    A shot without any asset nor file has nothing to show yet: it is left out.
    """
    sequences = {sequence["id"]: sequence["name"] for sequence in after.get("sequences", [])}
    known = shot_keys(project)
    changed: list[tuple[str, str]] = []
    for entry in after.get("shots", []):
        sequence, shot = sequences.get(entry.get("seq_id")), entry.get("name")
        if not (sequence and shot):
            continue
        new = _read_breakdown(after, sequence, shot)
        if new == _read_breakdown(before, sequence, shot):
            continue
        is_assembled = (sequence, shot) in known and find_shot_file(project, sequence, shot).is_file()
        if new.cast or is_assembled:
            changed.append((sequence, shot))
    return changed


def read_frame_ranges(project: Path) -> dict[tuple[str, str], tuple[int, int] | None]:
    """First and last frame of each shot of the planning, by sequence and name; None when nobody gave them."""
    planning = production.load_production(project.name)
    sequences = {sequence["id"]: sequence["name"] for sequence in planning["sequences"]}
    ranges: dict[tuple[str, str], tuple[int, int] | None] = {}
    for entry in planning["shots"]:
        if entry.get("seq_id") in sequences:
            frames = _frame_range(entry)
            ranges[sequences[entry["seq_id"]], entry["name"]] = (int(frames[0]), int(frames[1])) if frames else None
    return dict(sorted(ranges.items()))


def _read_breakdown(planning: dict[str, Any], sequence: str, shot: str, with_decors: bool = True) -> _Breakdown:
    """What the shot asks for. Without *with_decors*, those of the sequence are left out."""
    sequence_entry = production.find_sequence(planning, sequence)
    if sequence_entry is None:
        return _Breakdown()
    shot_entry = production.find_shot(planning, sequence_entry["id"], shot) or {}

    uses_sequence = bool(shot_entry.get("inherit_assets", True))
    cast: dict[str, _CastAsset] = {}
    if uses_sequence:
        cast = _cast_assets(planning, sequence_entry.get("assets") or [], with_decors=with_decors)
    for name, asset in _cast_assets(planning, shot_entry.get("assets") or []).items():
        # Cast by both: the shot asks for a number of copies, not for that many more.
        asset.count = max(asset.count, cast[name].count if name in cast else 0)
        cast[name] = asset
    return _Breakdown(cast, _frame_range(shot_entry), uses_sequence)


def _cast_assets(
    planning: dict[str, Any], links: Iterable[dict[str, Any]], *, with_decors: bool = True
) -> dict[str, _CastAsset]:
    cast: dict[str, _CastAsset] = {}
    for link in links:
        asset_type, name = _linked_asset(planning, link)
        if name and (with_decors or asset_type != DECOR_TYPE):
            count = max(1, int(link.get("count") or 1))
            cast[name] = _CastAsset(asset_type, count, str(link.get("version") or ""))
    return cast


def _linked_asset(planning: dict[str, Any], link: dict[str, Any]) -> tuple[str, str]:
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


def _frame_range(shot_entry: dict[str, Any]) -> tuple[float, float] | None:
    first, last = shot_entry.get("frame_start"), shot_entry.get("frame_end")
    if first is None or last is None or last < first:
        return None
    return float(first), float(last)
