"""Command line of activity, without the FLUX backend: the feeds of one FLUX root folder.

`flux-activity --root DIR events [--limit N] [--project P] [--user U]` prints the journal, newest first;
`flux-activity --root DIR mentions USER` prints the @mentions of an artist;
`flux-activity --root DIR log USER ACTION PROJECT [--file NAME]` appends one journal event.
Renames of artists and event listeners need the FLUX backend: here names compare as written, nobody listens.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from flux_activity.core.ports import PlainNames
from flux_activity.infrastructure.file_store import FileStore
from flux_activity.infrastructure.folder_files import FolderFiles
from flux_activity.services.journal import Journal
from flux_activity.services.mentions import Mentions


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code."""
    arguments = _parser().parse_args(argv)

    files = FolderFiles(arguments.root)
    store = FileStore()
    names = PlainNames()

    if arguments.command == "events":
        journal = Journal(store, files, names, _nobody_listens)
        _print(journal.events(arguments.limit, user=arguments.user, project=arguments.project))
        return 0

    if arguments.command == "mentions":
        mentions = Mentions(store, files, names, _nobody_listens, files.users)
        _print(mentions.for_user(arguments.user))
        return 0

    journal = Journal(store, files, names, _nobody_listens)
    written = journal.log_event(arguments.user, arguments.action, arguments.project, arguments.file)
    return 0 if written else 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-activity", description="FLUX activity feeds of one root folder.")
    parser.add_argument("--root", type=Path, required=True, help="the FLUX root folder (holds config/)")
    commands = parser.add_subparsers(dest="command", required=True)

    events = commands.add_parser("events", help="print the journal, newest first")
    events.add_argument("--limit", type=int, default=50)
    events.add_argument("--project")
    events.add_argument("--user")

    mentions = commands.add_parser("mentions", help="print the @mentions of an artist")
    mentions.add_argument("user")

    log = commands.add_parser("log", help="append one journal event")
    log.add_argument("user")
    log.add_argument("action", help="publish, import, connect, update or error")
    log.add_argument("project")
    log.add_argument("--file", help="the file the event is about")

    return parser


def _nobody_listens(kind: str, payload: dict[str, Any]) -> None:
    """Event sink of the command line: no listener outside the FLUX backend."""


def _print(document: object) -> None:
    sys.stdout.write(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
