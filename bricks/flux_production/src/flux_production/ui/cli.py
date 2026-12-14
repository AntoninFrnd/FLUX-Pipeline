"""Command line of production, without the FLUX backend: reads one project folder, changes nothing.

`flux-production scan PROJECT [--tokens FILE]` prints the assets and shots found on disk;
`flux-production folder PROJECT KIND [--type T] [--name N] [--seq S] [--shot H] [--tokens FILE]` prints the folder
of a planning entity (KIND asset, seq or shot) with its file count;
`flux-production ffmpeg` prints the ffmpeg the montage export would use.
The tokens are a tokens.json file given with --tokens (none: no type, no episode).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import cast

from flux_production.core.entity_paths import resolve_entity_rel
from flux_production.core.ports import Tokens
from flux_production.infrastructure.disk_scan import scan_project_assets, scan_project_shots
from flux_production.infrastructure.entity_folders import inspect_folder
from flux_production.infrastructure.ffmpeg import find_ffmpeg


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code."""
    arguments = _parser().parse_args(argv)

    if arguments.command == "ffmpeg":
        found = find_ffmpeg()
        _print({"ffmpeg": found})
        return 0 if found else 1

    project = Path(arguments.project)
    tokens = _read_tokens(arguments.tokens)

    if arguments.command == "scan":
        _print({"assets": scan_project_assets(project, tokens), "shots": scan_project_shots(project, tokens)})
        return 0

    rel = resolve_entity_rel(
        project, tokens, arguments.kind, arguments.type, arguments.name, arguments.seq, arguments.shot
    )
    if rel is None:
        _print({"rel_path": "", "exists": False, "file_count": 0})
        return 1
    _print(inspect_folder(project, rel))
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-production", description="FLUX production, read-only on one project.")
    commands = parser.add_subparsers(dest="command", required=True)

    scan = commands.add_parser("scan", help="print the assets and shots found on disk")
    scan.add_argument("project", help="the project folder")
    scan.add_argument("--tokens", type=Path, help="the project's tokens.json")

    folder = commands.add_parser("folder", help="print the folder of a planning entity")
    folder.add_argument("project", help="the project folder")
    folder.add_argument("kind", choices=["asset", "seq", "shot"])
    folder.add_argument("--type", default="")
    folder.add_argument("--name", default="")
    folder.add_argument("--seq", default="")
    folder.add_argument("--shot", default="")
    folder.add_argument("--tokens", type=Path, help="the project's tokens.json")

    commands.add_parser("ffmpeg", help="print the ffmpeg the montage export would use")
    return parser


def _read_tokens(path: Path | None) -> Tokens:
    if path is None:
        return {}
    data: object = json.loads(path.read_text(encoding="utf-8"))
    return cast("Tokens", data) if isinstance(data, dict) else {}


def _print(document: object) -> None:
    sys.stdout.write(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
