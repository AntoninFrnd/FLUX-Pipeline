"""Command line of the importer, without the FLUX backend: no publish store, so no entity is resolved here.

`flux-importer folders PROJECT [--parent REL]` lists the folders of a project folder;
`flux-importer files FOLDER` lists its files (no .json);
`flux-importer path-tokens PART... [--episode EP]` reads the entity tokens back from a project-relative path;
`flux-importer stamp FILE` prints the stamp a tagged import compares against.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flux_importer.core.entity import path_to_tokens
from flux_importer.infrastructure.project_files import list_files_immediate, list_folders, source_stamp


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code."""
    arguments = _parser().parse_args(argv)

    if arguments.command == "folders":
        _print(list_folders(Path(arguments.project), arguments.parent))
    elif arguments.command == "files":
        _print([str(file) for file in list_files_immediate(Path(arguments.folder))])
    elif arguments.command == "path-tokens":
        _print(path_to_tokens(arguments.parts, arguments.episode))
    else:
        _print(source_stamp(arguments.file))

    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-importer", description="Browse a project and read its paths.")
    commands = parser.add_subparsers(dest="command", required=True)

    folders = commands.add_parser("folders", help="folders of a project folder, hidden ones left out")
    folders.add_argument("project", help="the project folder")
    folders.add_argument("--parent", default="", help="a folder relative to the project")

    files = commands.add_parser("files", help="files of a folder, .json left out")
    files.add_argument("folder")

    tokens = commands.add_parser("path-tokens", help="entity tokens read back from a project-relative path")
    tokens.add_argument("parts", nargs="+", help="the path segments, e.g. assets char hero model main")
    tokens.add_argument("--episode", action="append", default=[], help="an episode token of the project")

    stamp = commands.add_parser("stamp", help="the stamp of a published file")
    stamp.add_argument("file")

    return parser


def _print(document: object) -> None:
    sys.stdout.write(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
