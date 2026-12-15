"""A supervisor enters any account without its password, on their own project only.

The pipe keeps the local identity and the running entry (IdentityStore); this service decides who may enter freely,
reading the role from roles.json each time, and logs each entry in <project setup>/sup_access.jsonl. An entry that
cannot be logged does not happen: the password is asked instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_roles.core import ranks
from flux_roles.core.ports import ActiveProject, IdentityStore, WriteJournal
from flux_roles.infrastructure.roles_file import ACCESS_JOURNAL_NAME, now_iso
from flux_roles.services.project_roles import ProjectRoles

log = get_logger(__name__)


@dataclass(frozen=True)
class SupervisorEntry:
    """Password-free entries of the supervisors of the active project."""

    roles: ProjectRoles
    identities: IdentityStore
    active_project: ActiveProject
    write_journal: WriteJournal

    def journal_path(self, project: str) -> Path:
        """The entry journal of *project*, beside its roles.json."""
        return self.roles.path(project).parent / ACCESS_JOURNAL_NAME

    def identity_is_supervisor(self) -> bool:
        """True when the local identity supervises the active project (role read now)."""
        project = self.active_project()
        identity = self.identities.local_identity()
        if not project or not identity:
            return False

        try:
            return self.roles.role_of(project, identity) == ranks.SUPERVISOR
        except (RuntimeError, OSError, ValueError) as exc:
            log.warning("cannot read the roles of %s: %s", project, exc)
            return False

    def is_free_entry(self, target: str, is_supervisor: bool | None = None) -> bool:
        """True when *target* opens without a password: one's own account, or a supervisor's entry."""
        if ranks.normalize_name(target) == self.identities.local_identity():
            return True
        return self.identity_is_supervisor() if is_supervisor is None else is_supervisor

    def enter_without_password(self, target: str) -> bool:
        """Apply a free entry to *target*. False when its password must be checked instead."""
        target = ranks.normalize_name(target)
        identity = self.identities.local_identity()
        if target == identity:
            self._leave(identity)
            return True

        if not self.identity_is_supervisor():
            return False

        # identity_is_supervisor() found an active project.
        project = self.active_project() or ""
        try:
            self._journal(project, "enter", identity, target)
        except OSError as exc:
            log.error("sup access refused, journal not written: %s", exc)
            return False

        self.identities.open_entry(project, target, identity)
        log.info("Supervisor %s entered the account of %s on %s", identity, target, project)
        return True

    def _leave(self, identity: str) -> None:
        # Back to one's own account: a running entry ends, logged when the share allows it.
        entry = self.identities.current_entry()
        if entry is not None:
            try:
                self._journal(entry["project"], "leave", identity, entry["user"])
            except OSError as exc:
                log.warning("sup access journal not written: %s", exc)
        self.identities.set_local_identity(identity)

    def _journal(self, project: str, action: str, by: str, user: str) -> None:
        line = {"at": now_iso(), "action": action, "by": by, "user": user, "project": project}
        self.write_journal(self.journal_path(project), line)
