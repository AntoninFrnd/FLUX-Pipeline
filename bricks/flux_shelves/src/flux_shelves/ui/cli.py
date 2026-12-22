"""Command line of the shelves, without the FLUX backend.

`flux-shelves --resources R versions DCC` lists the versions of a DCC with their status;
`flux-shelves --resources R install DCC VERSION` / `remove DCC VERSION` installs or removes its FLUX shelf;
`flux-shelves --resources R tools` prints the Maya tools and the saved selection;
`flux-shelves --resources R stale DCC VERSION` lists the old FLUX files.
Alone there is no live Houdini (HDAs come from the staging copy) and no ZBrush or Unreal driver.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from flux_runtime.json_files import FilePrefs

from flux_shelves.infrastructure.standalone import NoBridges, NoHoudini, no_build
from flux_shelves.infrastructure.user_dirs import machine_dirs, staging_dir
from flux_shelves.services.kit import ShelfKit, assemble
from flux_shelves.services.shelves import SUPPORTED_DCCS


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 when an install or removal failed)."""
    arguments = _parser().parse_args(argv)
    kit = assemble(
        prefs=FilePrefs(arguments.prefs),
        houdini=NoHoudini(),
        build_hda=no_build,
        bridges=NoBridges(),
        dirs=machine_dirs(),
        resources=arguments.resources,
        staging=staging_dir(os.environ),
    )

    try:
        ok, result = _apply(kit, arguments)
    except OSError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 0 if ok else 1


def _apply(kit: ShelfKit, arguments: argparse.Namespace) -> tuple[bool, object]:
    if arguments.command == "versions":
        versions = kit.shelves.versions(arguments.dcc)
        return True, {version: kit.shelves.is_installed(arguments.dcc, version) for version in versions}
    if arguments.command == "tools":
        return True, {"tools": kit.maya.tools(), "selected": kit.maya.selection()}
    if arguments.command == "stale":
        return True, kit.stale_files(arguments.version).scan(arguments.dcc, arguments.version)
    if arguments.command == "install":
        ok, message = kit.shelves.install(arguments.dcc, arguments.version)
        return ok, message
    ok, message = kit.shelves.remove(arguments.dcc, arguments.version)
    return ok, message


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-shelves", description="FLUX shelves of the DCCs of this machine.")
    parser.add_argument("--resources", type=Path, required=True, help="the shelves folder (maya/, houdini/, zbrush/)")
    parser.add_argument("--prefs", type=Path, default=Path("prefs.json"), help="the prefs file of this machine")
    commands = parser.add_subparsers(dest="command", required=True)

    versions = commands.add_parser("versions", help="versions of a DCC and whether its shelf is installed")
    versions.add_argument("dcc", choices=SUPPORTED_DCCS)
    commands.add_parser("tools", help="the Maya tools and the saved selection")
    for name in ("install", "remove", "stale"):
        command = commands.add_parser(name, help=f"{name} the FLUX shelf of a DCC version")
        command.add_argument("dcc", choices=SUPPORTED_DCCS)
        command.add_argument("version")
    return parser
