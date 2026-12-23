"""Command line of the brick, without FLUX; each command writes JSON.

`flux-usd inspect FILE` says what a USD file holds;
`flux-usd clean FILE RESULT --department D --name N --fps F` writes the file the department publishes;
`flux-usd check FILE --department D --name N --fps F` lists its problems, exit code 1 when one is blocking;
`flux-usd build-component PLAN FOLDER` assembles an asset from a JSON plan, exit code 1 when it waits for a department.
A file that cannot be read or written gives the exit code 2.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import cast

from flux_usd.core.component_plan import read_component_plan
from flux_usd.core.departments import DEPARTMENTS
from flux_usd.core.reports import Finding, Level, UsdFileError
from flux_usd.services.assembly.component import build_component
from flux_usd.services.format.checking import Expected, check_file
from flux_usd.services.format.cleaning import clean_file
from flux_usd.services.format.inspection import inspect_file


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code."""
    arguments = _parser().parse_args(argv)
    try:
        return _run(arguments)
    except (UsdFileError, ValueError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 2


def _run(arguments: argparse.Namespace) -> int:
    if arguments.command == "inspect":
        _print(asdict(inspect_file(arguments.file)))
        return 0
    if arguments.command == "build-component":
        plan = read_component_plan(_read_json(arguments.plan), arguments.plan.parent)
        report = build_component(plan, arguments.folder)
        _print(asdict(report))
        return _exit_code(report.findings)

    department = DEPARTMENTS[arguments.department]
    if arguments.command == "clean":
        report = clean_file(arguments.file, arguments.result, department, arguments.name, arguments.fps)
        _print(asdict(report))
        return 0

    frame_range = tuple(arguments.frames) if arguments.frames else None
    expected = Expected(arguments.name, arguments.fps, frame_range, arguments.up_axis, arguments.meters_per_unit)
    findings = check_file(arguments.file, department, expected)
    _print([asdict(finding) for finding in findings])
    return _exit_code(findings)


def _exit_code(findings: list[Finding]) -> int:
    return int(any(finding.level is Level.BLOCKING for finding in findings))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-usd", description="Read, clean, check and assemble USD files.")
    commands = parser.add_subparsers(dest="command", required=True)

    inspect = commands.add_parser("inspect", help="what the file holds")
    inspect.add_argument("file", type=Path)

    clean = commands.add_parser("clean", help="write the file that a department publishes")
    clean.add_argument("file", type=Path, help="the native export, never modified")
    clean.add_argument("result", type=Path)
    _add_expectations(clean)

    check = commands.add_parser("check", help="list the problems of a department file")
    check.add_argument("file", type=Path)
    _add_expectations(check)
    check.add_argument("--frames", type=float, nargs=2, metavar=("FIRST", "LAST"), help="frames to cover")
    check.add_argument("--up-axis", default="Y", choices=("Y", "Z"))
    check.add_argument("--meters-per-unit", type=float, default=1.0)

    component = commands.add_parser("build-component", help="assemble an asset from its department files")
    component.add_argument(
        "plan", type=Path, help="JSON: name, file_stem, geometry, and rig, groom, look, use_now if any"
    )
    component.add_argument("folder", type=Path, help="where the component is written")

    return parser


def _add_expectations(command: argparse.ArgumentParser) -> None:
    command.add_argument("--department", required=True, choices=sorted(DEPARTMENTS))
    command.add_argument("--name", required=True, help="name of the root prim")
    command.add_argument("--fps", type=float, required=True, help="frame rate of the project")


def _read_json(file: Path) -> dict[str, object]:
    try:
        document = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{file} is not a readable JSON file: {exc}") from exc
    if not isinstance(document, dict):
        raise ValueError(f"{file} does not hold a JSON object")
    return cast("dict[str, object]", document)


def _print(document: object) -> None:
    sys.stdout.write(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
