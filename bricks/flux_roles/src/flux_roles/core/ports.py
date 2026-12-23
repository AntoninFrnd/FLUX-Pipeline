"""What the project roles ask of the pipe they run in (ADR 0096, engine + ports).

The FLUX backend plugs in where roles.json lives, the active user, the studio's legacy supervisors, the account
aliases (an artist may have been renamed since the file was written), the refusal of a supervisor entry, the rule of
a valid artist name, the local identity with its running entry, and the active project. The brick's own command line
plugs in one roles.json file and plain names.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

# {"created_by": NAME | None, "members": {NAME: role}, "members_only": bool, "legacy": bool}, names upper case.
Roles = dict[str, Any]
# {"project", "user", "by"}: a supervisor working inside another account.
Entry = dict[str, str]
# One line of the supervisor entry journal.
JournalLine = dict[str, str]

# The roles.json of a project; raises RuntimeError while the pipe has no root.
RolesLocation = Callable[[str], Path]
# The user of the workstation, None or "" when nobody is logged in.
ActiveUser = Callable[[], str | None]
# Supervisors of a project created before roles existed.
LegacySupervisors = Callable[[], list[str]]
# The current name of an artist (follows renames); the name itself when it was never renamed.
CurrentName = Callable[[str], str]
# Why *user* may not act on *project* (a supervisor inside another account, out of its project), or None.
EntryRefusal = Callable[[str, str], str | None]
# True when the name can be an artist (a safe folder name).
ValidName = Callable[[str], bool]
# The project the workstation works on, or None.
ActiveProject = Callable[[], str | None]
# Append one line to the supervisor entry journal; raises OSError when it could not be written.
WriteJournal = Callable[[Path, JournalLine], None]


class IdentityStore(Protocol):
    """Who sits at the workstation, and the account a supervisor entered."""

    def local_identity(self) -> str:
        """The person at the workstation (upper case), whatever account is open."""
        ...

    def set_local_identity(self, user: str) -> None:
        """Open *user*'s own account: the running entry, if any, ends."""
        ...

    def current_entry(self) -> Entry | None:
        """The running supervisor entry, or None."""
        ...

    def open_entry(self, project: str, user: str, by: str) -> None:
        """Supervisor *by* enters *user*'s account on *project*."""
        ...


def same_name(name: str) -> str:
    """Names of a pipe without renames: a name is its own current name."""
    return name


def no_legacy_supervisors() -> list[str]:
    """A pipe without a studio list: a project without roles.json has no supervisor."""
    return []


def no_entry_refusal(project: str, user: str) -> str | None:
    """A pipe without supervisor entries never refuses."""
    return None


def any_non_empty_name(name: str) -> bool:
    """A pipe without account folders: any name that is not blank."""
    return bool(name.strip())
