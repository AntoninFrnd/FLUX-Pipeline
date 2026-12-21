"""The ports of the brick's own command line: one setup folder, nobody known, no FLUX feature behind.

Alone, the brick reads and drains the local queue, reads the project settings of a setup folder and lists the bot
tokens of this PC; recipients, mentions, the calendar and the production document need the FLUX backend.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flux_runtime.json_files import JsonEntry

NEEDS_BACKEND = "needs the FLUX backend"


@dataclass(frozen=True)
class FolderSetup:
    """Every project reads the same setup folder."""

    folder: Path

    def path(self, project: str, name: str) -> Path:
        """*name* in the setup folder."""
        return self.folder / name


class Nobody:
    """No FLUX account, no feed, no calendar, no production: every lookup answers nothing."""

    def names(self) -> list[str]:
        """No account."""
        return []

    def read(self, name: str) -> JsonEntry:
        """No User.json."""
        return {}

    def write(self, name: str, data: JsonEntry) -> bool:
        """Refused alone."""
        return False

    def aliases(self) -> dict[str, str]:
        """No alias."""
        return {}

    def resolve(self, name: str, aliases: dict[str, str]) -> str | None:
        """A name is its own account."""
        return name or None

    def same(self, first: str, second: str, aliases: dict[str, str] | None = None) -> bool:
        """Same name, case ignored."""
        return first.upper() == second.upper()

    def unread(self, user: str) -> list[JsonEntry]:
        """No mention."""
        return []

    def ping(self, author: str, text: str, project: str, *, kind: str, detail: str, entity: str, title: str) -> None:
        """Refused alone."""
        raise PermissionError(NEEDS_BACKEND)

    def items(self, project: str) -> list[JsonEntry]:
        """No calendar."""
        return []

    def resolved(self, project: str) -> list[JsonEntry]:
        """No calendar."""
        return []

    def respond(
        self, project: str, item_id: str, user: str, action: str, start: str | None, end: str | None
    ) -> JsonEntry:
        """Refused alone."""
        raise PermissionError(NEEDS_BACKEND)

    def role(self, project: str, user: str) -> str | None:
        """No role."""
        return None

    def can_validate(self, role: str) -> bool:
        """Nobody validates."""
        return False

    def load(self, project: str) -> JsonEntry:
        """No production."""
        return {}

    def update(self, entity: JsonEntry, key: str, patch: JsonEntry) -> None:
        """Refused alone."""
        raise PermissionError(NEEDS_BACKEND)

    def save(self, project: str, production: JsonEntry) -> bool:
        """Refused alone."""
        return False

    def describe(self, project: str, filename: str, user: str) -> tuple[str, str]:
        """Not a known publish."""
        return "", ""

    def production(self, project: str) -> JsonEntry:
        """No production."""
        return {}

    def shows(self, activity: JsonEntry, project: str, favorites: list[str], production: JsonEntry, name: str) -> bool:
        """Nobody follows anything."""
        return False


def no_production_hook(project: str, previous: JsonEntry, new: JsonEntry, author: str) -> None:
    """Nothing to notify alone."""


def no_user() -> str:
    """Nobody is logged in."""
    return ""


def no_headless() -> tuple[str, list[str], str]:
    """The headless bot needs the FLUX backend."""
    raise OSError(f"headless bot: {NEEDS_BACKEND}")
