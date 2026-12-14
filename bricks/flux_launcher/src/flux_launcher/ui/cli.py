"""Command line of the launcher, without the FLUX backend: detection alone, nothing chosen by hand.

`flux-launcher installed` prints {launcher key: exe} of every DCC found;
`flux-launcher candidates KEY` prints every install of one DCC, best first;
`flux-launcher launch KEY [--scene FILE]` starts it detached (no FLUX frame range, no Unreal host project).
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from flux_launcher.core.install_patterns import LAUNCHER_KEYS
from flux_launcher.core.ports import NO_EMPTY_SCENE_START, NoCustomPaths, no_default_scene
from flux_launcher.infrastructure.detached_process import start_detached
from flux_launcher.services.detection import Detector
from flux_launcher.services.launching import Launcher


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code."""
    arguments = _parser().parse_args(argv)
    detector = Detector(NoCustomPaths(), os.environ)

    if arguments.command == "installed":
        _print(detector.installed())
        return 0

    if arguments.command == "candidates":
        _print(detector.candidates(arguments.key))
        return 0

    launcher = Launcher(detector, start_detached, os.environ, NO_EMPTY_SCENE_START, no_default_scene)
    return 0 if launcher.launch_dcc(arguments.key, arguments.scene) else 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-launcher", description="Find and start the DCCs of this machine.")
    commands = parser.add_subparsers(dest="command", required=True)
    keys = sorted(LAUNCHER_KEYS)

    commands.add_parser("installed", help="print every DCC found and its exe")

    candidates = commands.add_parser("candidates", help="print every install of one DCC, best first")
    candidates.add_argument("key", choices=keys)

    launch = commands.add_parser("launch", help="start a DCC detached")
    launch.add_argument("key", choices=keys)
    launch.add_argument("--scene", help="the scene file to open")

    return parser


def _print(document: object) -> None:
    sys.stdout.write(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
