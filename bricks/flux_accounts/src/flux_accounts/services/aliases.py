"""The alias table of the pipe: renamed artists shown and compared under their current name."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeVar

from flux_runtime.logs import get_logger

from flux_accounts.core import aliases as rules
from flux_accounts.core.aliases import AliasTable
from flux_accounts.core.names import normalize_name
from flux_accounts.core.ports import AliasesLocation, UserRecords
from flux_accounts.infrastructure import aliases_file

log = get_logger(__name__)

Stored = TypeVar("Stored")


@dataclass(frozen=True)
class Aliases:
    """Old name -> current name, read from the pipe's alias table at each call."""

    location: AliasesLocation
    records: UserRecords

    def table(self) -> AliasTable:
        """{OLD: CURRENT}; {} while the pipe has no root or the file does not exist."""
        try:
            path = self.location()
        except RuntimeError:
            return {}
        return aliases_file.read_table(path)

    def resolve_user(self, name: Stored, table: AliasTable | None = None) -> Stored | str:
        """The current name of *name*; pass *table* (from table()) when resolving many names in a loop."""
        return rules.resolve_user(name, self.table() if table is None else table)

    def same_user(self, first: object, second: object, table: AliasTable | None = None) -> bool:
        """True when *first* and *second* are the same artist (case ignored, renames followed)."""
        return rules.same_user(first, second, self.table() if table is None else table)

    def is_retired_name(self, name: object) -> bool:
        """True when *name* belonged to an artist who was renamed since."""
        return rules.is_retired_name(name, self.table())

    def record_rename(self, old: str, new: str) -> AliasTable:
        """Add OLD -> NEW to the table; raises OSError (or RuntimeError without a root) when not written."""
        table = aliases_file.record_rename(self.location(), old, new)
        log.info("Alias recorded '%s' -> '%s'", normalize_name(old), normalize_name(new))
        return table

    def follow_rename(self, name: str | None) -> str | None:
        """A name saved on this workstation, renamed on another one: the new name.

        Without this the workstation would keep writing as the retired name and recreate an empty folder for it.
        Unchanged when the name was never renamed, still has its own folder, or the pipe has no root.
        """
        if not name:
            return name

        old = normalize_name(name)
        try:
            new = str(self.resolve_user(old))
            if new != old and not self.records.exists(name) and self.records.exists(new):
                log.info("Saved user '%s' was renamed '%s', following", name, new)
                return new
        except (OSError, RuntimeError) as exc:
            log.warning("follow_rename %s: %s", name, exc)
        return name

    def token(self) -> str | None:
        """A short token that changes with the table, None without one."""
        try:
            return aliases_file.table_token(self.location())
        except RuntimeError:
            return None
