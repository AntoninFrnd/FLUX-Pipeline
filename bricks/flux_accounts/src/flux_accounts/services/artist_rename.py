"""Rename an artist: their records move, the old name becomes an alias, this workstation follows.

Logs and documents keep the old name: readers resolve it through the alias table. The active user of the pipe is not
this service's business: the pipe follows it after a rename succeeded.
"""

from __future__ import annotations

from dataclasses import dataclass

from flux_runtime.logs import get_logger

from flux_accounts.core.aliases import can_take_name
from flux_accounts.core.errors import AccountError
from flux_accounts.core.names import normalize_name
from flux_accounts.core.ports import UserRecords, ValidName
from flux_accounts.services.aliases import Aliases
from flux_accounts.services.local_identity import LocalIdentity

log = get_logger(__name__)


@dataclass(frozen=True)
class ArtistRename:
    """Renames that never give an artist someone else's history."""

    records: UserRecords
    aliases: Aliases
    identity: LocalIdentity
    valid_name: ValidName

    def rename(self, old: str, new: str) -> str:
        """Rename artist *old* to *new* (upper case); returns the message. AccountError when refused."""
        old, new = normalize_name(old), normalize_name(new)
        self._check(old, new)

        try:
            self.records.rename(old, new)
        except OSError as exc:
            log.error("rename_user %s -> %s failed: %s", old, new, exc)
            raise AccountError(f"Échec du renommage : {exc}") from exc

        # The folder already moved: a lost alias only shows old logs under the old name, the rename stands.
        try:
            self.aliases.record_rename(old, new)
        except (OSError, RuntimeError) as exc:
            log.error("rename_user %s -> %s: alias not recorded: %s", old, new, exc)

        self.identity.follow_user_rename(old, new)
        log.info("Renamed artist '%s' -> '%s'", old, new)
        return f"{old} renommé en {new}"

    def _check(self, old: str, new: str) -> None:
        if not new:
            raise AccountError("Le nom ne peut pas être vide.")
        if new == old:
            raise AccountError("Le nouveau nom est identique.")
        if not self.valid_name(new):
            raise AccountError(f"Nom invalide : {new}")
        if not self.records.exists(old):
            raise AccountError(f"Artiste introuvable : {old}")
        if self.records.exists(new):
            raise AccountError(f"Un artiste nommé {new} existe déjà.")
        if not can_take_name(old, new, self.aliases.table()):
            raise AccountError(f"{new} a appartenu à un autre artiste, son historique le suit.")
