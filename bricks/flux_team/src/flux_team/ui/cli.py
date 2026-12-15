"""Command line of the team chat records, without the FLUX backend: one team journal folder.

`flux-team --folder F show` prints the merged records (channels, groups, reactions, pins);
`flux-team --folder F write USER OPS [--lead]` checks and appends OPS (a JSON list of {op, rid?, fields?}) as USER;
`flux-team attach --into DIR SOURCE` copies SOURCE into the attachment folder DIR.
Every channel is open to everyone and nobody has a role: access lists and roles need the FLUX backend.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import cast

from flux_team.core.errors import TeamError
from flux_team.core.ports import EveryoneAccess, NoRoles, Operation
from flux_team.infrastructure.attachment_files import attach
from flux_team.infrastructure.plain_journal import PlainJournal
from flux_team.services.team_channels import TeamChannels

# One folder is one project: the project name is never shown.
_PROJECT = "project"


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 when a change or a file was refused)."""
    arguments = _parser().parse_args(argv)

    try:
        result = _apply(arguments)
    except (TeamError, ValueError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 0


def _apply(arguments: argparse.Namespace) -> object:
    if arguments.command == "attach":
        return attach(arguments.into, arguments.source)

    team = _team_of_folder(arguments.folder)
    if arguments.command == "show":
        return team.read(_PROJECT)["records"]

    operations = json.loads(arguments.operations)
    if not isinstance(operations, list):
        raise ValueError("OPS : une liste JSON d'operations")
    return team.write(_PROJECT, cast("list[Operation]", operations), arguments.user, arguments.lead)


def _team_of_folder(folder: Path | None) -> TeamChannels:
    if folder is None:
        raise ValueError("--folder : le dossier du journal d'equipe")

    def location(project: str) -> Path:
        return folder

    return TeamChannels(folder=location, journal=PlainJournal(), access=EveryoneAccess(), rights=NoRoles())


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-team", description="Team chat records of one journal folder.")
    parser.add_argument("--folder", type=Path, help="the team journal folder (<AUTHOR>.jsonl files)")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("show", help="the merged records")

    write = commands.add_parser("write", help="check and append operations")
    write.add_argument("user", help="who writes them")
    write.add_argument("operations", help="a JSON list of {op, rid?, fields?}")
    write.add_argument("--lead", action="store_true", help="write as a lead (channels, groups, pins)")

    attach_file = commands.add_parser("attach", help="copy a file into an attachment folder")
    attach_file.add_argument("--into", type=Path, required=True, help="the attachment folder")
    attach_file.add_argument("source", help="the local file to copy")

    return parser
