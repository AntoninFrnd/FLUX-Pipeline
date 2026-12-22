"""Command line of the accounts, without the FLUX backend: one folder of artists.

`flux-accounts --folder F list` prints every artist's profile;
`flux-accounts --folder F new-id FIRST LAST` prints the identifier a new artist would get;
`flux-accounts --folder F rename OLD NEW` renames an artist and records the alias;
`flux-accounts --folder F resolve NAMES...` prints the current name of each;
`flux-accounts --folder F password USER [NEW]` sets (or removes) USER's password;
`flux-accounts --folder F check USER [PASSWORD]` exits 0 when USER may enter with PASSWORD.
Any non-blank name is valid and nobody is logged in: the name rule and the active user need the FLUX backend.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flux_runtime.json_files import FilePrefs

from flux_accounts.core.errors import AccountError
from flux_accounts.core.ports import any_non_empty_name
from flux_accounts.infrastructure.account_folder import ALIASES_FILE_NAME, PREFS_FILE_NAME, FolderRecords
from flux_accounts.services.aliases import Aliases
from flux_accounts.services.artist_rename import ArtistRename
from flux_accounts.services.local_identity import LocalIdentity
from flux_accounts.services.passwords import Passwords
from flux_accounts.services.profiles import Profiles


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 when a change or an entry was refused)."""
    arguments = _parser().parse_args(argv)

    try:
        result = _apply(arguments.folder, arguments)
    except (AccountError, ValueError, OSError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    if arguments.command == "check" and result is False:
        return 1
    return 0


def _apply(folder: Path, arguments: argparse.Namespace) -> object:
    records = FolderRecords(folder)
    aliases = Aliases(location=lambda: folder / ALIASES_FILE_NAME, records=records)
    prefs = FilePrefs(folder / PREFS_FILE_NAME)
    profiles = Profiles(records=records, aliases=aliases)
    passwords = Passwords(records=records, prefs=prefs)

    if arguments.command == "list":
        return [profiles.read(name) for name in records.names()]

    if arguments.command == "new-id":
        return profiles.new_user_id(arguments.first_name, arguments.last_name)

    if arguments.command == "rename":
        identity = LocalIdentity(prefs=prefs, active_user=lambda: None, aliases=aliases, records=records)
        renames = ArtistRename(records=records, aliases=aliases, identity=identity, valid_name=any_non_empty_name)
        return renames.rename(arguments.old, arguments.new)

    if arguments.command == "resolve":
        table = aliases.table()
        return {name: aliases.resolve_user(name, table) for name in arguments.names}

    if arguments.command == "password":
        return {"has_password": passwords.set_password(arguments.user, arguments.new)}

    return passwords.can_enter(arguments.user, arguments.password)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-accounts", description="Artist accounts of one folder.")
    parser.add_argument("--folder", type=Path, required=True, help="one sub-folder per artist, aliases.json beside")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("list", help="every artist's profile")

    new_id = commands.add_parser("new-id", help="the identifier a new artist would get")
    new_id.add_argument("first_name")
    new_id.add_argument("last_name")

    rename = commands.add_parser("rename", help="rename an artist, the old name becomes an alias")
    rename.add_argument("old")
    rename.add_argument("new")

    resolve = commands.add_parser("resolve", help="the current name of each name")
    resolve.add_argument("names", nargs="+")

    password = commands.add_parser("password", help="set a password, or remove it without NEW")
    password.add_argument("user")
    password.add_argument("new", nargs="?")

    check = commands.add_parser("check", help="exit 0 when the artist may enter")
    check.add_argument("user")
    check.add_argument("password", nargs="?")

    return parser
