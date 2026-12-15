"""Who authenticated on this workstation, and the account entry in progress.

Two names on a workstation: the active user (whose rights apply) and the local identity (who really authenticated
here, in the workstation's prefs). A supervisor of the active project may enter another account (the roles decide and
log it): the active user changes, the identity does not, and the entry {project, user, by} is kept here. While an
entry runs, nothing may act outside its project. A safeguard like the password itself (ADR 0065, 0087): the prefs and
the shared files can be edited by hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from flux_accounts.core.names import normalize_name
from flux_accounts.core.ports import ActiveUser, Entry, MachinePrefs, UserRecords
from flux_accounts.services.aliases import Aliases

IDENTITY_KEY = "local_identity"
ENTRY_KEY = "sup_entry"


@dataclass(frozen=True)
class LocalIdentity:
    """The identity of this workstation and its supervisor entry, kept in the workstation's prefs."""

    prefs: MachinePrefs
    active_user: ActiveUser
    aliases: Aliases
    records: UserRecords

    def local_identity(self) -> str:
        """Who authenticated on this workstation; the active user when nobody did yet."""
        stored = self.aliases.follow_rename(normalize_name(self.prefs.get(IDENTITY_KEY)))
        if stored and self.records.exists(stored):
            return stored
        return normalize_name(self.active_user())

    def set_local_identity(self, user: str) -> None:
        """*user* authenticated here (password, or an account without one): no entry is left."""
        self.prefs.set(IDENTITY_KEY, normalize_name(user))
        self.prefs.set(ENTRY_KEY, None)

    def open_entry(self, project: str, user: str, by: str) -> None:
        """*by* (the local identity) now acts as *user* on *project* only."""
        self.prefs.set(IDENTITY_KEY, normalize_name(by))
        self.prefs.set(ENTRY_KEY, {"project": project, "user": normalize_name(user), "by": normalize_name(by)})

    def forget(self) -> None:
        """First launch: nothing from a previous install may grant an access."""
        self.prefs.set(IDENTITY_KEY, None)
        self.prefs.set(ENTRY_KEY, None)

    def current_entry(self) -> Entry | None:
        """The running entry {project, user, by}; None when the active user is their own."""
        try:
            stored = self.prefs.get(ENTRY_KEY)
            active = normalize_name(self.active_user())
        except (RuntimeError, OSError):
            return None

        if not isinstance(stored, dict):
            return None
        entry = cast("dict[str, object]", stored)
        if not entry.get("project") or normalize_name(entry.get("user")) != active:
            return None
        return {"project": str(entry["project"]), "user": active, "by": normalize_name(entry.get("by"))}

    def refusal(self, project: str | None = None, user: str | None = None) -> str | None:
        """Why the running entry forbids acting outside its project; None when it does not."""
        entry = self.current_entry()
        if entry is None or (user is not None and normalize_name(user) != entry["user"]):
            return None
        if project is not None and project == entry["project"]:
            return None
        return (
            f"Compte de {entry['user']} ouvert par {entry['by']} pour le projet {entry['project']} "
            "seulement : reviens sur ton compte d'abord."
        )

    def follow_user_rename(self, old: str, new: str) -> None:
        """An artist was renamed on this workstation: the identity and the entry follow."""
        if normalize_name(self.prefs.get(IDENTITY_KEY)) == old:
            self.prefs.set(IDENTITY_KEY, new)

        stored = self.prefs.get(ENTRY_KEY)
        if not isinstance(stored, dict):
            return
        entry = cast("dict[str, object]", stored)
        followed = {
            **entry,
            "user": new if normalize_name(entry.get("user")) == old else entry.get("user"),
            "by": new if normalize_name(entry.get("by")) == old else entry.get("by"),
        }
        if followed != entry:
            self.prefs.set(ENTRY_KEY, followed)
