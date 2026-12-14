"""Command line of the review player, without the FLUX backend: the Keyframe exe is detected, never chosen.

`flux-review status` prints the installed exe and the state of the external API;
`flux-review open FILE... [--title T] [--no-siblings]` opens the files in Keyframe, in order.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from flux_review.core.errors import KeyframeError
from flux_review.core.ports import no_configured_exe
from flux_review.infrastructure.detached_process import start_detached
from flux_review.services.player import KeyframePlayer


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 when Keyframe could not open anything)."""
    arguments = _parser().parse_args(argv)
    player = KeyframePlayer(no_configured_exe, start_detached, os.environ)

    if arguments.command == "status":
        _print(player.status())
        return 0

    items = [{"path": file, "label": ""} for file in arguments.files]
    try:
        _print(player.open_media(items, arguments.title, with_siblings=not arguments.no_siblings))
    except KeyframeError as exc:
        sys.stderr.write(f"{exc.code}: {exc}\n")
        return 1

    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-review", description="Open pipeline videos in Keyframe Pro.")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("status", help="print the installed Keyframe and the state of its external API")

    open_files = commands.add_parser("open", help="open files in Keyframe, in order")
    open_files.add_argument("files", nargs="+", help="the videos or images to open")
    open_files.add_argument("--title", default="FLUX", help="name of the timeline")
    open_files.add_argument("--no-siblings", action="store_true", help="do not import the other videos of the folders")

    return parser


def _print(document: object) -> None:
    sys.stdout.write(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
