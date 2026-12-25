"""Assemble again what reads a publish, once its live version has moved, a shot whose breakdown has changed, or
the whole project once its frame rate or its units have changed.

An assembled file reads its departments through `live/`, but only writing it again takes in a new department, holds a
broken version, or brings back a file that waited. Nothing here raises: the change that asked for it already stands.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from core.project_setup import is_project_root
from core.tokens_store import load_tokens, shot_keys
from flux_naming import layout
from flux_naming.constants import DECOR_TYPE
from flux_naming.naming import parse_filename
from flux_naming.tokens import names_of_type
from flux_runtime.logs import get_logger
from flux_usd import BuildReport, Level

from features.usd._assembling import ProjectSettings, added_steps, project_settings
from features.usd._shot_lines import STEPS, find_shot_file, sequence_line, shot_steps, shot_tokens
from features.usd.asset_assembly import assemble_assembly, assembly_state, dressing_line
from features.usd.asset_component import assemble_asset
from features.usd.component_file import asset_tokens
from features.usd.department_versions import base_in_asset
from features.usd.shot_assembly import shot_state
from features.usd.shot_render import assemble_shot_to_render

log = get_logger(__name__)


@dataclass(frozen=True)
class _Reader:
    """An assembled file to write again."""

    label: str
    """What the artist calls it: `hero`, `010/0020`."""
    assemble: Callable[[], BuildReport]


@dataclass(frozen=True)
class AssemblySettings:
    every_file: ProjectSettings
    added_steps: dict[str, str]
    """Only the shots read them."""


def refresh_readers(folder: Path, base: str) -> tuple[BuildReport | None, str]:
    """Assemble the asset, the decor or the shots that read *base*, published in *folder*.

    One report for all of them, or None and why there is none; no reason when nothing reads *base*.
    """
    project = next(filter(is_project_root, Path(folder).resolve().parents), None)
    if project is None:
        return None, f"no project above {folder}"
    try:
        readers = list(_find_readers(project, Path(folder).resolve(), base))
    except Exception as exc:  # a damaged settings file: the publish already stands
        log.exception("What reads %s is not known", base)
        return None, _reason(exc)
    return _assemble_all(readers)


def refresh_shot(project: Path, sequence: str, shot: str) -> tuple[BuildReport | None, str]:
    """Assemble one shot, whose breakdown has changed: the report, or None and why there is none."""
    return _assemble_all([_shot_reader(project, sequence, shot)])


def assembly_settings(project: Path) -> AssemblySettings:
    """The settings of *project* that its assembled files depend on."""
    return AssemblySettings(project_settings(project), added_steps(project))


def refresh_project(project: Path, previous: AssemblySettings) -> None:
    """Assemble the decors, then the shots, that do not follow the *previous* settings any more.

    An asset is not concerned: it has the frame rate and the units of the files published for it.
    """
    current = assembly_settings(project)
    if current == previous:
        return
    readers: list[_Reader] = []
    if current.every_file != previous.every_file:
        readers += [_asset_reader(project, name) for name in _assembled_decors(project)]
    readers += [_shot_reader(project, sequence, shot) for sequence, shot in _assembled_shots(project)]
    _, problem = _assemble_all(readers)
    if problem:
        log.warning("Not assembled with the new settings of %s: %s", project.name, problem)


def _assemble_all(readers: list[_Reader]) -> tuple[BuildReport | None, str]:
    reports: list[BuildReport] = []
    problems: list[str] = []
    for reader in readers:
        try:
            reports.append(reader.assemble())
        except Exception as exc:  # a file held open, USD itself: the others still have to follow
            log.exception("%s is not assembled", reader.label)
            problems.append(f"{reader.label}: {_reason(exc)}" if len(readers) > 1 else _reason(exc))
    if not reports:
        return None, "; ".join(problems)

    merged = BuildReport([], [])
    for report in reports:
        merged.files.extend(report.files)
        merged.findings.extend(report.findings)
    return merged, "; ".join(problems)


def _reason(exc: Exception) -> str:
    """What *exc* says, or its name when it says nothing: the artist always gets a reason."""
    return str(exc) or type(exc).__name__


# ── Who reads a publish ────────────────────────────────────────────────────────


def _find_readers(project: Path, folder: Path, base: str) -> Iterator[_Reader]:
    slots = parse_filename(base)
    if slots is None:
        yield from _product_readers(project, folder)
    elif slots["is_shot"]:
        if slots["step"] in {step.name for step in shot_steps(project)}:
            yield _shot_reader(project, slots["seq"], slots["shot"])
    elif base_in_asset(project, slots["name"], slots["step"]) == base:
        yield _asset_reader(project, slots["name"])


def _product_readers(project: Path, folder: Path) -> Iterator[_Reader]:
    """The decor whose dressing is in *folder*, or the shots of the sequence that publishes there."""
    for decor in names_of_type(load_tokens(project), DECOR_TYPE):
        if dressing_line(project, decor).folder.resolve() == folder:
            yield _asset_reader(project, decor)
            return
    for sequence, shot in _assembled_shots(project):
        if folder in _sequence_folders(project, shot_tokens(project, sequence, shot)):
            yield _shot_reader(project, sequence, shot)


def _sequence_folders(project: Path, entity: dict[str, str]) -> Iterator[Path]:
    """Where the sequence of the shot publishes, one folder per department."""
    for department in STEPS:
        folder, _ = sequence_line(project, entity, department)
        yield folder.resolve()


def _shot_reader(project: Path, sequence: str, shot: str) -> _Reader:
    def assemble() -> BuildReport:
        # A shot still waiting for its camera is no news for who publishes its animation: only its own report is given.
        report, _ = assemble_shot_to_render(project, sequence, shot)
        return report

    return _Reader(f"{sequence}/{shot}", assemble)


def _asset_reader(project: Path, name: str) -> _Reader:
    """An asset or a decor. The first time it exists, the decors and the shots that waited for it take it in."""

    def assemble() -> BuildReport:
        asset = asset_tokens(project, name)
        is_new = not layout.usd_entry_file(project, asset).is_file()
        is_decor = asset["type"] == DECOR_TYPE
        report = assemble_assembly(project, name) if is_decor else assemble_asset(project, name)
        if is_new and report.files:
            # Their own problems are said by their own tab: the artist who publishes the asset has nothing to do there.
            _assemble_all(list(_waiting_readers(project, name)))
        return report

    return _Reader(name, assemble)


def _waiting_readers(project: Path, name: str) -> Iterator[_Reader]:
    for decor in names_of_type(load_tokens(project), DECOR_TYPE):
        state = assembly_state(project, decor)
        if state is None:
            continue
        copies = {copy.name for copy in state.copies if copy.asset == name}
        if not copies.isdisjoint(state.waiting):
            yield _asset_reader(project, decor)
    copy_of_asset = re.compile(rf"{re.escape(name)}\d*")
    for sequence, shot in _assembled_shots(project):
        state = shot_state(project, sequence, shot)
        if state and any(map(copy_of_asset.fullmatch, state.waiting)):
            yield _shot_reader(project, sequence, shot)


def _assembled_decors(project: Path) -> Iterator[str]:
    for name in names_of_type(load_tokens(project), DECOR_TYPE):
        if layout.usd_entry_file(project, {"type": DECOR_TYPE, "name": name}).is_file():
            yield name


def _assembled_shots(project: Path) -> Iterator[tuple[str, str]]:
    """The shots that already have a file: a shot that nobody has worked on does not get one from its sequence."""
    for sequence, shot in shot_keys(project):
        if find_shot_file(project, sequence, shot).is_file():
            yield sequence, shot


# ── What the artist reads ──────────────────────────────────────────────────────


def not_followed(report: BuildReport | None, problem: str) -> list[str]:
    """Why what reads a publish did not take it in, empty when it did."""
    reasons = [problem] if problem else []
    if report is None:
        return reasons
    for finding in report.findings:
        if finding.level is Level.BLOCKING or not report.files:
            reasons.append(f"{finding.code}: {finding.message}")
    return reasons
