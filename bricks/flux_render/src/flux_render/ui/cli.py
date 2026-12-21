"""Command line of the render brick, without the FLUX backend.

`flux-render alf SPEC.json` prints the Alfred script of a job spec (the RenderJobSpec fields as JSON);
`flux-render sequence PATH` finds the image sequence behind a frame, a pattern or a folder;
`flux-render env FILE` prints a studio environment file as the render code reads it;
`flux-render shares LIMITS_CONFIG` prints the farm Shares of an engine's limits.config.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flux_render.core.job_spec import RenderJobSpec, to_alf
from flux_render.core.limits_config import parse_shares
from flux_render.infrastructure.image_sequence import find
from flux_render.services.render_settings import read_environment


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 when the input is refused)."""
    arguments = _parser().parse_args(argv)
    try:
        output = _run(arguments)
    except (OSError, ValueError, TypeError) as exc:  # JobValidationError, SequenceError are ValueErrors
        sys.stderr.write(f"{exc}\n")
        return 1
    sys.stdout.write(output if isinstance(output, str) else json.dumps(output, indent=2, default=str) + "\n")
    return 0


def _run(arguments: argparse.Namespace) -> object:
    path = Path(arguments.path)
    if arguments.command == "alf":
        return to_alf(RenderJobSpec(**json.loads(path.read_text(encoding="utf-8"))), strict=False)
    if arguments.command == "sequence":
        return find(arguments.path)
    if arguments.command == "env":
        return read_environment(path)
    return parse_shares(path.read_text(encoding="utf-8"))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-render", description="FLUX farm render: job scripts and farm files.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("alf", "the Alfred script of a job spec (JSON file of RenderJobSpec fields)"),
        ("sequence", "the image sequence behind a frame, a pattern or a folder"),
        ("env", "a studio environment file as the render code reads it"),
        ("shares", "the farm Shares of a limits.config"),
    ):
        commands.add_parser(name, help=help_text).add_argument("path")
    return parser
