"""Command line of the brick, without FLUX; each command writes JSON.

`flux-usd inspect FILE` says what a USD file holds;
`flux-usd clean FILE RESULT --department D --prim P --fps F` writes the file the department publishes;
`flux-usd check FILE --department D --prim P --fps F` lists its problems, exit code 1 when one is blocking;
`flux-usd build-component PLAN FOLDER` assembles an asset from a JSON plan, exit code 1 when it waits for a department;
`flux-usd build-assembly PLAN FOLDER` and `flux-usd build-shot PLAN FOLDER` do the same for a decor and for a shot;
`flux-usd build-render PLAN FOLDER` writes how the shot is rendered.
A file that cannot be read or written gives the exit code 2.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import cast

from flux_usd.core.assembly_plan import read_assembly_plan
from flux_usd.core.component_plan import read_component_plan
from flux_usd.core.departments import DEPARTMENTS
from flux_usd.core.render_plan import read_render_plan
from flux_usd.core.reports import BuildReport, Finding, Level, UsdFileError
from flux_usd.core.shot_plan import read_shot_plan
from flux_usd.services.assembly.assembly import build_assembly
from flux_usd.services.assembly.component import build_component
from flux_usd.services.assembly.render import build_render
from flux_usd.services.assembly.shot import build_shot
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
    if arguments.command.startswith("build-"):
        report = _build(arguments)
        _print(asdict(report))
        return _exit_code(report.findings)

    department = DEPARTMENTS[arguments.department]
    if arguments.command == "clean":
        report = clean_file(arguments.file, arguments.result, department, arguments.prim, arguments.fps, arguments.lod)
        _print(asdict(report))
        return 0

    frame_range = tuple(arguments.frames) if arguments.frames else None
    expected = Expected(arguments.prim, arguments.fps, frame_range, arguments.up_axis, arguments.meters_per_unit)
    findings = check_file(arguments.file, department, expected)
    _print([asdict(finding) for finding in findings])
    return _exit_code(findings)


def _build(arguments: argparse.Namespace) -> BuildReport:
    document = _read_json(arguments.plan)
    plan_folder = arguments.plan.parent
    if arguments.command == "build-assembly":
        return build_assembly(read_assembly_plan(document, plan_folder), arguments.folder)
    if arguments.command == "build-shot":
        return build_shot(read_shot_plan(document, plan_folder), arguments.folder)
    if arguments.command == "build-render":
        return build_render(read_render_plan(document, plan_folder), arguments.folder)
    return build_component(read_component_plan(document, plan_folder), arguments.folder)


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
    clean.add_argument("--lod", default="", help="level of detail that a point cache was made on")

    check = commands.add_parser("check", help="list the problems of a department file")
    check.add_argument("file", type=Path)
    _add_expectations(check)
    check.add_argument("--frames", type=float, nargs=2, metavar=("FIRST", "LAST"), help="frames to cover")
    check.add_argument("--up-axis", default="Y", choices=("Y", "Z"))
    check.add_argument("--meters-per-unit", type=float, default=1.0)

    component = commands.add_parser("build-component", help="assemble an asset from its department files")
    component.add_argument(
        "plan", type=Path, help="JSON: name, file_stem, geometry; rig, groom, look, made_on, use_now, retired if any"
    )
    component.add_argument("folder", type=Path, help="where the component is written")

    assembly = commands.add_parser("build-assembly", help="assemble a decor from its assets")
    assembly.add_argument("plan", type=Path, help="JSON: name, file_stem, fps, copies, and layers if any")
    assembly.add_argument("folder", type=Path, help="where the decor is written")

    shot = commands.add_parser("build-shot", help="assemble a shot from its casting and its departments")
    shot.add_argument(
        "plan", type=Path, help="JSON: file_stem, fps, frame_range, and copies, layers, elements, removed if any"
    )
    shot.add_argument("folder", type=Path, help="where the shot is written")

    render = commands.add_parser("build-render", help="write the render settings and the AOVs of a shot")
    render.add_argument("plan", type=Path, help="JSON: file_stem, shot, output, and levels if any")
    render.add_argument("folder", type=Path, help="where the settings are written")

    return parser


def _add_expectations(command: argparse.ArgumentParser) -> None:
    command.add_argument("--department", required=True, choices=sorted(DEPARTMENTS))
    command.add_argument("--prim", required=True, help="hero, or in a shot /assets/char/hero01")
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
