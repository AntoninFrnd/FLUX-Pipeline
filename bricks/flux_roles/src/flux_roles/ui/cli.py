"""Command line of the project roles, without the FLUX backend: one roles.json file.

`flux-roles --file F show [--as USER] [USERS...]` prints every artist with their role and what USER may do;
`flux-roles --file F init CREATOR` starts the file with its creator as supervisor;
`flux-roles --file F set ACTOR TARGET ROLE` gives ROLE to TARGET;
`flux-roles --file F remove ACTOR TARGET [USERS...]` takes TARGET off the project;
`flux-roles --file F claim USER` makes USER supervisor of a file that has none.
Names compare as written (case ignored): renames, studio supervisors and supervisor entries need the FLUX backend.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flux_roles.core.errors import RoleError
from flux_roles.core.ports import any_non_empty_name, no_entry_refusal, no_legacy_supervisors, same_name
from flux_roles.core.ranks import ROLES
from flux_roles.services.project_roles import ProjectRoles

# One file is one project: the project name only shows in messages.
_PROJECT = "project"


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 when the roles refused the change)."""
    arguments = _parser().parse_args(argv)
    roles = _roles_of_file(arguments.file)

    try:
        result = _apply(roles, arguments)
    except (RoleError, ValueError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 0


def _roles_of_file(file: Path) -> ProjectRoles:
    def location(project: str) -> Path:
        return file

    # Without a logged-in user, every command names its actor.
    return ProjectRoles(
        location=location,
        active_user=lambda: None,
        legacy_supervisors=no_legacy_supervisors,
        current_name=same_name,
        entry_refusal=no_entry_refusal,
        valid_name=any_non_empty_name,
    )


def _apply(roles: ProjectRoles, arguments: argparse.Namespace) -> object:
    if arguments.command == "show":
        return roles.summary(_PROJECT, arguments.users, arguments.as_user or "")

    if arguments.command == "init":
        roles.init_project(_PROJECT, arguments.creator)
        return roles.read(_PROJECT)

    if arguments.command == "set":
        return roles.set_role(_PROJECT, arguments.target, arguments.role, actor=arguments.actor)

    if arguments.command == "remove":
        return roles.remove(_PROJECT, arguments.target, arguments.users, actor=arguments.actor)

    return roles.claim_supervisor(_PROJECT, arguments.user)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-roles", description="Roles of the artists of one roles.json file.")
    parser.add_argument("--file", type=Path, required=True, help="the roles.json to read and write")
    commands = parser.add_subparsers(dest="command", required=True)

    show = commands.add_parser("show", help="every artist with their role")
    show.add_argument("users", nargs="*", help="artists to list besides the ones of the file")
    show.add_argument("--as", dest="as_user", help="whose rights to show")

    init = commands.add_parser("init", help="start the file: the creator is supervisor")
    init.add_argument("creator")

    set_role = commands.add_parser("set", help="give a role to an artist")
    set_role.add_argument("actor", help="who gives it")
    set_role.add_argument("target", help="who receives it")
    set_role.add_argument("role", choices=ROLES)

    remove = commands.add_parser("remove", help="take an artist off the project")
    remove.add_argument("actor", help="who removes")
    remove.add_argument("target", help="who leaves")
    remove.add_argument("users", nargs="*", help="artists who stay, on a project that had everyone")

    claim = commands.add_parser("claim", help="become supervisor of a file that has none")
    claim.add_argument("user")

    return parser
