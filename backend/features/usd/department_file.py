"""Turn the USD that Maya or Houdini exported into the file that a department publishes.

Nothing is published here: the publish store copies the result into a version, and stays the only one that writes there.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from flux_folders import fps_of
from flux_runtime.logs import get_logger
from flux_usd import DEPARTMENTS, Expected, Finding, check_file, clean_file, inspect_file

from features.folder_manager import api as folder_manager
from features.usd.outside_files import is_outside

log = get_logger(__name__)


def prepare_department(project: Path, department: str, prim: str, export: Path, destination: Path) -> list[Finding]:
    """Write in *destination* what *department* publishes from *export*, and answer every problem of the result.

    *prim* is the name of the asset, or in a shot the path of the element. The export is not modified. Refusing to
    publish on a blocking problem is the job of the caller, and so is copying the files outside the project
    (`embed_outside_files`): they are no problem here. Raises KeyError for an unknown department, UsdFileError
    when a file cannot be read or written, ValueError when *prim* is not a prim path.
    """
    rules = DEPARTMENTS[department]
    expected = _expected(project, prim)

    report = clean_file(export, destination, rules, prim, expected.fps)
    log.info("%s of %s cleaned: %s removed, %s moved", department, prim, len(report.removed), len(report.moved))
    problems = check_file(destination, rules, expected)
    embedded = _find_paths_outside(project, destination)
    return [problem for problem in problems if not _is_solved(problem, embedded)]


def _find_paths_outside(project: Path, file: Path) -> set[str]:
    """The paths of the textures and other files that *file* reads outside *project*, as written."""
    paths: set[str] = set()
    for external in inspect_file(file).external_files:
        if external.exists and is_outside(project, Path(external.resolved)):
            paths.add(external.path)
    return paths


def _is_solved(problem: Finding, embedded: set[str]) -> bool:
    """A file of another disk only has an absolute path until it is copied beside the publish."""
    return problem.code == "absolutePath" and problem.where in embedded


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
