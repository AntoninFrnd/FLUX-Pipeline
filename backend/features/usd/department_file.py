"""Turn the USD that Maya or Houdini exported into the file that a department publishes.

Nothing is published here: the publish store copies the result into a version, and stays the only one that writes there.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from flux_folders import fps_of
from flux_runtime.logs import get_logger
from flux_usd import DEPARTMENTS, Expected, Finding, Level, check_file, clean_file, inspect_file

from features.folder_manager import api as folder_manager

log = get_logger(__name__)


def prepare_department(project: Path, department: str, prim: str, export: Path, destination: Path) -> list[Finding]:
    """Write in *destination* what *department* publishes from *export*, and answer every problem of the result.

    *prim* is the name of the asset, or in a shot the path of the element. The export is not modified. Refusing to
    publish on a blocking problem is the job of the caller. Raises KeyError for an unknown department, UsdFileError
    when a file cannot be read or written, ValueError when *prim* is not a prim path.
    """
    rules = DEPARTMENTS[department]
    expected = _expected(project, prim)

    report = clean_file(export, destination, rules, prim, expected.fps)
    log.info("%s of %s cleaned: %s removed, %s moved", department, prim, len(report.removed), len(report.moved))
    return [*check_file(destination, rules, expected), *_find_paths_outside(project, destination)]


def _find_paths_outside(project: Path, file: Path) -> list[Finding]:
    """One finding for each texture or other file that *file* reads outside *project*, which does not travel with it."""
    findings: list[Finding] = []
    for external in inspect_file(file).external_files:
        if not _is_inside(project, Path(external.resolved)):
            message = f"outside the project ({external.resolved}): it is missing on another machine"
            findings.append(Finding(Level.WARNING, "outsideProject", external.path, message))
    return findings


def _is_inside(project: Path, file: Path) -> bool:
    # A folder of the project may be a link to another disk: the path as written counts too.
    is_written_inside = file.is_relative_to(project.absolute())
    return is_written_inside or file.resolve().is_relative_to(project.resolve())


def _expected(project: Path, prim: str) -> Expected:
    """What the settings of the project ask of every USD file."""
    config = folder_manager.read_project_config(project) or {}
    usd = cast("dict[str, Any]", config.get("usd") or {})
    return Expected(
        prim,
        fps_of(config),
        up_axis=usd.get("up_axis", "Y"),
        meters_per_unit=usd.get("meters_per_unit", 1.0),
    )
