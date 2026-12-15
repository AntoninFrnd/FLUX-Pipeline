"""The artist's identifier and display profile (first and last name kept for display only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from flux_accounts.core import names
from flux_accounts.core.aliases import old_names_of
from flux_accounts.core.passwords import record_in
from flux_accounts.core.ports import UserRecords
from flux_accounts.services.aliases import Aliases

FIRST_NAME_KEY = "first_name"
LAST_NAME_KEY = "last_name"

# {"id", "first_name", "last_name", "has_password"}.
Profile = dict[str, Any]


@dataclass(frozen=True)
class Profiles:
    """Identifiers never given twice, and the display name of each artist."""

    records: UserRecords
    aliases: Aliases

    def taken_names(self) -> set[str]:
        """Current artists and retired names: never given to a new artist."""
        return set(self.records.names()) | set(self.aliases.table())

    def new_user_id(self, first_name: str, last_name: str) -> str:
        """The identifier a new artist *first_name* *last_name* gets; ValueError without usable letters."""
        return names.make_user_id(first_name, last_name, self.taken_names())

    def id_for_rename(self, first_name: str, last_name: str, current: str) -> str:
        """The identifier artist *current* gets when renamed to *first_name* *last_name*."""
        own_old_names = old_names_of(current, self.aliases.table())
        return names.id_for_rename(first_name, last_name, current, self.taken_names(), own_old_names)

    def read(self, user: str) -> Profile:
        """The display profile of *user*: identifier, first and last name, password set or not."""
        data = self.records.read(user)
        return {
            "id": user,
            FIRST_NAME_KEY: str(data.get(FIRST_NAME_KEY) or ""),
            LAST_NAME_KEY: str(data.get(LAST_NAME_KEY) or ""),
            "has_password": record_in(data) is not None,
        }

    def write(self, user: str, first_name: object, last_name: object) -> Profile:
        """Store the display first and last name of *user* (empty clears them); OSError when not written."""
        data = self.records.read(user)
        data[FIRST_NAME_KEY] = names.clean_display_name(first_name)
        data[LAST_NAME_KEY] = names.clean_display_name(last_name)
        if not self.records.write(user, data):
            raise OSError(f"cannot write user settings for '{user}'")
        return self.read(user)
