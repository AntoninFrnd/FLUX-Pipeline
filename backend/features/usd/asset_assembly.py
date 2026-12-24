"""Assemble the USD of a decor: the copies of assets chosen for it, placed by its set dressing.

The list of the copies has no other home than the decor itself, in its `customLayerData.flux`. The assets and the
dressing are read through `live/`; a dressing that cannot be read gives its place to the last one that could.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.tokens_store import load_tokens
from flux_naming import layout
from flux_naming.constants import DECOR_TYPE, PRODUCT_LAYOUT
from flux_naming.naming import build_product_filename, get_base_name, project_token
from flux_naming.tokens import type_of_name
from flux_usd import AssemblyPlan, AssetCopy, BuildReport, Finding, Level, build_assembly

from features.usd import _assembling as assembling
from features.usd._assembling import Published, PublishLine, SoundBuild

_DRESSING = "dressing"


@dataclass(frozen=True)
class DecorCopy:
    """One copy of an asset in a decor. The set dressing places it."""

    name: str
    """Name of its prim, with its number: `lamp01`."""
    asset: str
    variants: Mapping[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True)
class AssemblyState:
    """What a decor says of itself."""

    copies: tuple[DecorCopy, ...]
    versions: dict[str, str] = field(default_factory=dict[str, str])
    """The version of the dressing, under `dressing`, the last time the decor was written."""
    waiting: dict[str, str] = field(default_factory=dict[str, str])
    """Why the dressing is held on that version, or why a copy is left out."""


def assemble_assembly(project: Path, name: str) -> BuildReport:
    """Write the decor *name* again, and answer what was written and every problem found.

    No file means that nothing changed on disk. Raises ValueError when *name* is not a decor of the project,
    UsdFileError when a file cannot be written or when the present decor cannot be read.
    """
    return _assemble(project, name, None)


def set_assembly_copies(project: Path, name: str, copies: Iterable[DecorCopy]) -> BuildReport:
    """Make *copies* the whole content of the decor *name*, then assemble it.

    When no file is written, the former list stays. Raises like `assemble_assembly`, and ValueError for an unknown
    asset, for two copies with one name or for a decor that would contain itself.
    """
    contents = tuple(sorted(copies, key=lambda copy: copy.name))
    if len({copy.name for copy in contents}) < len(contents):
        raise ValueError(f"two copies of {name} have the same name")
    if name in _decors_inside(project, contents):
        raise ValueError(f"the decor {name} would contain itself")
    return _assemble(project, name, contents)


def assembly_state(project: Path, name: str) -> AssemblyState | None:
    """What the decor *name* holds and waits for, None when it was never written."""
    return _read_state(_assembly_file(project, name))


# ── Where things are ───────────────────────────────────────────────────────────


def _asset_type(project: Path, name: str) -> str:
    asset_type = type_of_name(load_tokens(project), name)
    if asset_type is None:
        raise ValueError(f"unknown asset in {project.name}: {name}")
    return asset_type


def _assembly_file(project: Path, name: str) -> Path:
    if _asset_type(project, name) != DECOR_TYPE:
        raise ValueError(f"not a decor: {name}")
    return layout.usd_entry_file(project, {"type": DECOR_TYPE, "name": name})


def dressing_line(project: Path, name: str) -> PublishLine:
    """Where the set dressing of the decor *name* is published."""
    decor = {"project": project_token(project), "type": DECOR_TYPE, "name": name}
    base = get_base_name(build_product_filename(decor, PRODUCT_LAYOUT))
    return PublishLine(layout.product_dir(project, decor, PRODUCT_LAYOUT), base)


def _decors_inside(project: Path, copies: Iterable[DecorCopy]) -> set[str]:
    """Every decor found in *copies*, at any depth."""
    found: set[str] = set()
    pending = [copy.asset for copy in copies]
    while pending:
        asset = pending.pop()
        if asset in found or _asset_type(project, asset) != DECOR_TYPE:
            continue
        found.add(asset)
        state = assembly_state(project, asset)
        if state is not None:
            pending += [copy.asset for copy in state.copies]
    return found


# ── Build ──────────────────────────────────────────────────────────────────────


def _assemble(project: Path, name: str, new_copies: tuple[DecorCopy, ...] | None) -> BuildReport:
    entry = _assembly_file(project, name)
    line = dressing_line(project, name)
    while True:
        state, dressing = _read_state(entry), line.live()
        copies = new_copies if new_copies is not None else state and state.copies
        if copies is None:
            message = "no asset was put in this decor yet: there is nothing to assemble"
            return BuildReport([], [Finding(Level.WARNING, "noCopies", name, message)])

        with assembling.staging_folder(entry) as staging:
            built = _build(project, name, copies, dressing, state, staging)
            report = built.report
            if not report.files:
                return report
            _write_state(Path(report.files[0]), AssemblyState(copies, built.versions, built.waiting))

            def is_current(state: AssemblyState | None = state, dressing: Published | None = dressing) -> bool:
                return _read_state(entry) == state and line.live() == dressing

            files = assembling.put_in_place(report.files, entry, is_current)
        if files is not None:
            return BuildReport(files, report.findings)


def _build(
    project: Path,
    name: str,
    copies: tuple[DecorCopy, ...],
    dressing: Published | None,
    state: AssemblyState | None,
    staging: Path,
) -> SoundBuild:
    line = dressing_line(project, name)
    cast, missing = _asset_copies(project, copies)

    def build(sources: Mapping[str, Published]) -> BuildReport:
        layers = tuple(published.file for published in sources.values())
        settings = assembling.project_settings(project)
        stem = _assembly_file(project, name).stem
        return build_assembly(AssemblyPlan(name=name, file_stem=stem, copies=cast, layers=layers, **settings), staging)

    def last_sound(key: str, broken: Published) -> tuple[str, Published] | None:
        version = state.versions.get(key) if state else None
        held = line.at(version) if version else None
        return (key, held) if held and held.file != broken.file else None

    built = assembling.build_around_broken({_DRESSING: dressing} if dressing else {}, build, last_sound)
    built.report.findings.extend(missing)
    built.waiting.update({finding.where: f"{finding.code}: {finding.message}" for finding in missing})
    return built


def _asset_copies(project: Path, copies: tuple[DecorCopy, ...]) -> tuple[tuple[AssetCopy, ...], list[Finding]]:
    """The copies to build, and the problem of those that have no USD yet."""
    cast: list[AssetCopy] = []
    missing: list[Finding] = []
    for copy in copies:
        asset_type = _asset_type(project, copy.asset)
        file = layout.usd_entry_file(project, {"type": asset_type, "name": copy.asset})
        if file.is_file():
            cast.append(AssetCopy(copy.name, asset_type, file, copy.variants, asset_type == DECOR_TYPE))
        else:
            missing.append(assembling.not_assembled(copy.name, file))
    return tuple(cast), missing


# ── State ──────────────────────────────────────────────────────────────────────


def _write_state(file: Path, state: AssemblyState) -> None:
    # USD keeps no list of dictionaries: the copies are under their name, which is unique.
    copies: dict[str, Any] = {}
    for copy in state.copies:
        copies[copy.name] = {"asset": copy.asset, "variants": dict(copy.variants)}
    assembling.write_notes(file, {**asdict(state), "copies": copies})


def _read_state(entry: Path) -> AssemblyState | None:
    notes = assembling.read_notes(entry)
    if notes is None:
        return None

    copies: list[DecorCopy] = []
    for name, copy in sorted(notes["copies"].items()):
        copies.append(DecorCopy(name, copy["asset"], dict(copy["variants"])))
    return AssemblyState(tuple(copies), dict(notes["versions"]), dict(notes["waiting"]))
