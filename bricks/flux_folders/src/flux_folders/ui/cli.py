"""Command line of the folder manager, without the FLUX backend.

`flux-folders projects ROOT` lists the projects of a projects folder;
`flux-folders config PROJECT` creates or heals project.json and prints it with its warnings;
`flux-folders presets PROJECT` lists the template presets of a project.
Creating assets, sequences and shots needs the pipe's tokens store, so it runs through the FLUX backend only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flux_folders.infrastructure.preset_library import list_presets
from flux_folders.infrastructure.standalone import PlainJsonFiles, SetupFolder, no_identity_hook
from flux_folders.services.project_config import ProjectConfigs
from flux_folders.services.projects import project_names


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code."""
    arguments = _parser().parse_args(argv)
    folder = Path(arguments.folder)

    result: object
    if arguments.command == "projects":
        result = project_names(folder)
    elif arguments.command == "config":
        config, warnings = ProjectConfigs(SetupFolder(), PlainJsonFiles(), no_identity_hook).ensure(folder)
        result = {"config": config, "warnings": warnings}
    else:
        result = list_presets(folder)

    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-folders", description="Folder manager tools that run without FLUX.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("projects", help="list the projects of a projects folder").add_argument("folder")
    commands.add_parser("config", help="create or heal project.json and print it").add_argument("folder")
    commands.add_parser("presets", help="list the template presets of a project").add_argument("folder")
    return parser
