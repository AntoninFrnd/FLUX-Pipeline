"""What the accounts ask of the pipe they run in (ADR 0096, engine + ports).

The FLUX backend plugs in the artist records (user_spec/<name>/ and its User.json), where the alias table lives, the
rule of a valid artist name, the per-machine prefs and the active user. The brick's own command line plugs in one
folder:
one sub-folder and user.json per artist, aliases.json and prefs.json beside them.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

# The data an artist keeps on the shared drive (display name, password record, the pipe's own keys).
UserData = dict[str, Any]
# {"project", "user", "by"}: a supervisor working inside another account.
Entry = dict[str, str]

# The alias table file; raises RuntimeError while the pipe has no root.
AliasesLocation = Callable[[], Path]
# True when the name can be an artist (a safe folder name).
ValidName = Callable[[str], bool]
# The user of the workstation, None or "" when nobody is logged in.
ActiveUser = Callable[[], str | None]


class UserRecords(Protocol):
    """The artists of the pipe and the data each keeps."""

    def names(self) -> list[str]:
        """Every artist, sorted."""
        ...

    def exists(self, name: str) -> bool:
        """True when *name* is an artist (False for an unsafe name)."""
        ...

    def read(self, name: str) -> UserData:
        """The data of *name*, {} when there is none or it is unreadable."""
        ...

    def write(self, name: str, data: UserData) -> bool:
        """Replace the data of *name*; False when the write failed."""
        ...

    def rename(self, old: str, new: str) -> None:
        """Move artist *old* and their data to *new*; raises OSError when the share refused it."""
        ...


class MachinePrefs(Protocol):
    """Prefs of this workstation, never on the shared drive."""

    def get(self, key: str) -> object:
        """The value stored under *key*, None when there is none."""
        ...

    def set(self, key: str, value: object) -> None:
        """Store *value* under *key* (None clears it)."""
        ...


def any_non_empty_name(name: str) -> bool:
    """A pipe without its own name rule: any name that is not blank."""
    return bool(name.strip())
