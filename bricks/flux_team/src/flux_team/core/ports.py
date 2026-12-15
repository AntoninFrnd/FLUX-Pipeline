"""What the team chat asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in the team folder of a project, the per author journals the TOOL pages already use, the
access rule of a TOOL page (people, roles, renamed artists) and the project roles. The brick's own command line plugs
in one folder, its plain journal, an access that lets everyone in and a pipe without roles.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

# One merged record of the team journal: {rid, kind, <fields>, _created_by, _created_at, _by, _at}.
Record = dict[str, Any]
# One change sent by the chat widget: {op: put | del, rid?, fields?}.
Operation = dict[str, Any]
# The folder of a project's team journal; raises RuntimeError while the pipe has no root.
ProjectFolder = Callable[[str], Path]


class RecordJournal(Protocol):
    """Records kept as per author journals: every writer appends to its own file, reading merges them."""

    def read(self, folder: Path, known_etag: str | None = None) -> dict[str, Any]:
        """{etag, unchanged, records}; only {etag, unchanged: True} when *known_etag* is still current."""
        ...

    def write(self, folder: Path, operations: list[Operation], user: str) -> dict[str, Any]:
        """Append *operations* to *user*'s journal: {rids, etag}."""
        ...


class AccessRule(Protocol):
    """Who sees a channel, from its access stored as JSON text."""

    def restricts(self, text: str) -> bool:
        """True when the access names somebody; raises ValueError when the text is not a valid access."""
        ...

    def admits(self, text: str, user: str, role: str | None) -> bool:
        """True when *user* (with *role* on the project) is one of the people the access names."""
        ...


@dataclass(frozen=True)
class Standing:
    """What a person is on a project, for the channels: may they manage them, and their role."""

    manages_channels: bool
    role: str | None


class ChannelRights(Protocol):
    """The project roles, asked only when a channel is restricted."""

    def standing(self, project: str, user: str) -> Standing:
        """Whether *user* manages the channels of *project* (they then see every one), and their role."""
        ...


class EveryoneAccess:
    """A pipe without access lists: every channel is open to everyone."""

    def restricts(self, text: str) -> bool:
        return False

    def admits(self, text: str, user: str, role: str | None) -> bool:
        return True


class NoRoles:
    """A pipe without project roles: nobody manages the channels, nobody has a role."""

    def standing(self, project: str, user: str) -> Standing:
        return Standing(manages_channels=False, role=None)
