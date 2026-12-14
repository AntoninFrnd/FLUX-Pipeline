"""Command line of the team calendar, without the FLUX backend: one calendar.json file.

`flux-calendar --file F list` prints the items;
`flux-calendar --file F add USER TITLE START [--end D] [--owner O] [--note N] [--link L]` adds a commitment, or a
proposal when the owner is someone else;
`flux-calendar --file F respond USER ITEM accept|postpone|decline [--start D] [--end D]` answers a proposal;
`flux-calendar --file F delete USER ITEM` removes an item.
Names compare as written (case ignored): renames of artists, pings and the publish band need the FLUX backend.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flux_calendar.core.commitments import ANSWERS
from flux_calendar.core.errors import CalendarError, CalendarForbidden
from flux_calendar.core.ports import Item, plain_same_user
from flux_calendar.infrastructure.calendar_file import CalendarFile
from flux_calendar.services.team_calendar import TeamCalendar

# The file store ignores the project key: one file is one calendar.
_PROJECT = ""


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 when the calendar refused the change)."""
    arguments = _parser().parse_args(argv)
    calendar = TeamCalendar(CalendarFile(arguments.file), plain_same_user)
    document = calendar.load(_PROJECT)

    if arguments.command == "list":
        _print(document["items"])
        return 0

    try:
        item = _apply(calendar, document, arguments)
    except (CalendarError, CalendarForbidden) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    calendar.save(_PROJECT, document)
    _print(item)
    return 0


def _apply(calendar: TeamCalendar, document: dict[str, object], arguments: argparse.Namespace) -> Item:
    if arguments.command == "add":
        return calendar.create_item(
            document,
            arguments.user,
            arguments.title,
            arguments.owner,
            arguments.start,
            arguments.end,
            arguments.note,
            arguments.link,
        )

    if arguments.command == "respond":
        return calendar.respond(
            document, arguments.item, arguments.user, arguments.answer, arguments.start, arguments.end
        )

    return calendar.delete_item(document, arguments.item, arguments.user)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-calendar", description="Team calendar of one calendar.json file.")
    parser.add_argument("--file", type=Path, required=True, help="the calendar.json to read and write")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("list", help="print the items")

    add = commands.add_parser("add", help="add a commitment, or a proposal to --owner")
    add.add_argument("user", help="who adds it")
    add.add_argument("title")
    add.add_argument("start", help="first day, YYYY-MM-DD")
    add.add_argument("--end", help="last day (default: the first day)")
    add.add_argument("--owner", default="", help="who commits (default: the user)")
    add.add_argument("--note", default="")
    add.add_argument("--link", default="", help="an asset, shot or task the item is about")

    respond = commands.add_parser("respond", help="answer a proposal made to the user")
    respond.add_argument("user", help="who answers (the owner of the item)")
    respond.add_argument("item", help="the item id")
    respond.add_argument("answer", choices=ANSWERS)
    respond.add_argument("--start", help="new first day, for postpone")
    respond.add_argument("--end", help="new last day, for postpone")

    delete = commands.add_parser("delete", help="remove an item (its author or owner)")
    delete.add_argument("user")
    delete.add_argument("item", help="the item id")

    return parser


def _print(document: object) -> None:
    sys.stdout.write(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
