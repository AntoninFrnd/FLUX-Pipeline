"""What the notify brick needs from its host, as Protocols. The FLUX backend plugs them in (features/notify/api.py).

Alone (the brick's own CLI) the queue, the settings files and the bot token work; the people, accounts, mentions,
calendar and production ports are FLUX's and answer "nobody" / "nothing" without it.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from flux_runtime.json_files import JsonEntry


class SetupFiles(Protocol):
    """The setup folder of a project on the share (_flux_setup/)."""

    def path(self, project: str, name: str) -> Path:
        """The file *name* in the setup folder of *project*."""
        ...


class People(Protocol):
    """The FLUX accounts and their User.json (one file per author)."""

    def names(self) -> list[str]:
        """Every account name."""
        ...

    def read(self, name: str) -> JsonEntry:
        """The User.json document of *name*, {} when missing."""
        ...

    def write(self, name: str, data: JsonEntry) -> bool:
        """Store the User.json document of *name*; False when it could not be written."""
        ...


class Accounts(Protocol):
    """Aliases between account names (a renamed account keeps its old name)."""

    def aliases(self) -> dict[str, str]:
        """The alias table {old name: current name}."""
        ...

    def resolve(self, name: str, aliases: dict[str, str]) -> str | None:
        """The current account of *name*, None when unknown."""
        ...

    def same(self, first: str, second: str, aliases: dict[str, str] | None = None) -> bool:
        """True when both names are the same person."""
        ...


class Mentions(Protocol):
    """The personal mention feed (features.activity)."""

    def unread(self, user: str) -> list[JsonEntry]:
        """The unread mentions of *user*."""
        ...

    def ping(self, author: str, text: str, project: str, *, kind: str, detail: str, entity: str, title: str) -> None:
        """Record a mention written by *author* (its @names are the recipients) and notify them."""
        ...


class Calendar(Protocol):
    """The project calendar (features.calendar)."""

    def items(self, project: str) -> list[JsonEntry]:
        """The stored items of *project*."""
        ...

    def resolved(self, project: str) -> list[JsonEntry]:
        """The items of *project* with their computed status (late, done...)."""
        ...

    def respond(
        self, project: str, item_id: str, user: str, action: str, start: str | None, end: str | None
    ) -> JsonEntry:
        """Answer a proposal as *user* and save the calendar; returns the item. Raises ValueError / PermissionError."""
        ...


class TaskBoard(Protocol):
    """The production document and the project roles (features.production, features.roles)."""

    def role(self, project: str, user: str) -> str | None:
        """The role of *user* in *project*, None when they have none."""
        ...

    def can_validate(self, role: str) -> bool:
        """True for a role that may approve or refuse a task (lead, supervisor)."""
        ...

    def load(self, project: str) -> JsonEntry:
        """The production document of *project*."""
        ...

    def update(self, entity: JsonEntry, key: str, patch: JsonEntry) -> None:
        """Apply *patch* to the step detail *key* of *entity*, in place."""
        ...

    def save(self, project: str, production: JsonEntry) -> bool:
        """Store the production document; False when it could not be written."""
        ...


class PublishFeed(Protocol):
    """Who sees a publish in their personal feed (ADR 0045, features.activity and features.production)."""

    def describe(self, project: str, filename: str, user: str) -> tuple[str, str]:
        """(entity, step) of the published file, ("", "") when its name is not a FLUX publish."""
        ...

    def production(self, project: str) -> JsonEntry:
        """The production document of *project*, {} when there is none."""
        ...

    def shows(self, activity: JsonEntry, project: str, favorites: list[str], production: JsonEntry, name: str) -> bool:
        """True when the feed of *name* (with these favorites and their assignments) shows *activity*."""
        ...


# The account logged in on this PC ("" when none): the author of a DM left for another PC's bot.
CurrentUser = Callable[[], str]
# (exe, args, working dir) of the headless bot process of this install (ADR 0076).
HeadlessCommand = Callable[[], tuple[str, list[str], str]]
# The production hook called after a DM button changed a task (the new assignee is notified, as in the app).
ProductionChanged = Callable[[str, JsonEntry, JsonEntry, str], None]
