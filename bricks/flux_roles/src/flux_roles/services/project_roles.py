"""The roles of a project read from and written to its roles.json, by the rules of core.ranks.

Every read goes back to the file, so a role changed on another workstation counts at once. A supervisor working
inside another account acts on the project of that entry only: the pipe's entry refusal is asked before anything.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_roles.core import ranks
from flux_roles.core.errors import RoleError
from flux_roles.core.ports import (
    ActiveUser,
    CurrentName,
    EntryRefusal,
    LegacySupervisors,
    Roles,
    RolesLocation,
    ValidName,
)
from flux_roles.infrastructure.roles_file import read_roles_file, roles_file_lock, write_roles_file

log = get_logger(__name__)

NOTE_FR = (
    "Garde-fou contre l'erreur, pas une securite : un compte sans mot de passe peut etre choisi par n'importe qui."
)


@dataclass(frozen=True)
class ProjectRoles:
    """Roles of the projects of one pipe, with the pipe's notion of user, names and entries plugged in."""

    location: RolesLocation
    active_user: ActiveUser
    legacy_supervisors: LegacySupervisors
    current_name: CurrentName
    entry_refusal: EntryRefusal
    valid_name: ValidName

    def path(self, project: str) -> Path:
        """The roles.json of *project*; raises RuntimeError while the pipe has no root."""
        return self.location(project)

    def read(self, project: str) -> Roles:
        """{created_by, members {NAME: role}, members_only, legacy}, under the current names. Never raises."""
        try:
            path = self.path(project)
        except RuntimeError:
            return {"created_by": None, "members": {}, "members_only": False, "legacy": True}

        stored = read_roles_file(path)
        if stored is None:
            # Created before roles: the studio names its supervisors (none by default).
            members = {
                ranks.normalize_name(name): ranks.SUPERVISOR
                for name in self.legacy_supervisors()
                if ranks.normalize_name(name)
            }
            return {"created_by": None, "members": self._current(members), "members_only": False, "legacy": True}

        created_by = ranks.normalize_name(str(stored.get("created_by") or "")) or None
        members = ranks.clean_members(stored.get("members"))
        return {
            "created_by": created_by,
            "members": self._current(members),
            "members_only": stored.get("members_only") is True,
            "legacy": False,
        }

    def is_on_project(self, project: str, user: str | None = None) -> bool:
        """True when *user* (default: the active user) works on *project*; also true when nobody is logged in."""
        who = self._who(user)
        return not who or ranks.is_on_project(self.read(project), who)

    def people(self, project: str, users: Iterable[str]) -> list[str]:
        """Names of the artists on *project*, *users* being the artists of the pipe."""
        return sorted(ranks.members_with(self.read(project), users))

    def role_of(self, project: str, user: str | None, roles: Roles | None = None) -> str | None:
        """Role of *user* on the project, None without a user."""
        name = ranks.normalize_name(user)
        if not name:
            return None
        return ranks.role_in(roles or self.read(project), name)

    def can(self, project: str, action: str, user: str | None = None, roles: Roles | None = None) -> bool:
        """True when *user* (default: the active user) may do *action* on the project."""
        if action not in ranks.ACTIONS:
            raise ValueError(f"action inconnue '{action}'")
        who = self._who(user)
        if self.entry_refusal(project, who):
            return False
        return ranks.has_rank(self.role_of(project, who, roles), action)

    def require(self, project: str, action: str, user: str | None = None) -> None:
        """Raise RoleError when *user* (default: the active user) may not do *action*."""
        if self.can(project, action, user):
            return

        who = self._who(user)
        refused = self.entry_refusal(project, who)
        if refused:
            raise RoleError(refused)

        needed = ranks.LABELS[ranks.ACTIONS[action]]
        if not who:
            raise RoleError(f"Connecte-toi a ton compte : role {needed} requis sur {project}")
        role = self.role_of(project, who) or ranks.DEFAULT_ROLE
        raise RoleError(f"Role {needed} requis sur {project} (tu es {ranks.LABELS[role]})")

    def set_role(self, project: str, target: str, new_role: str, actor: str | None = None) -> Roles:
        """Give *new_role* to *target* (as *actor*, default the active user). Returns the roles after the change."""
        actor = self._who(actor)
        target = ranks.normalize_name(target)
        if not self.valid_name(target):
            raise ValueError(f"Nom d'artiste invalide : {target!r}")
        self._refuse_out_of_entry(project, actor)

        path = self.path(project)
        with roles_file_lock(path):
            roles = self.read(project)
            ranks.check_set_role(roles, actor, target, new_role)
            members = {**roles["members"], target: new_role}
            write_roles_file(path, {**roles, "members": members}, actor)

        log.info("Role of %s on %s set to %s by %s", target, project, new_role, actor)
        return self.read(project)

    def remove(self, project: str, target: str, users: Iterable[str], actor: str | None = None) -> Roles:
        """Take *target* off the project (as *actor*, default the active user). Returns the roles after the change.

        On a project that had everyone, the other artists of the pipe (*users*) are written in first: they stay.
        """
        actor = self._who(actor)
        target = ranks.normalize_name(target)
        self._refuse_out_of_entry(project, actor)

        path = self.path(project)
        with roles_file_lock(path):
            roles = self.read(project)
            ranks.check_remove(roles, actor, target)
            members = ranks.members_with(roles, users)
            members.pop(target, None)
            write_roles_file(path, {**roles, "members": members, "members_only": True}, actor)

        log.info("%s taken off %s by %s", target, project, actor)
        return self.read(project)

    def forget(self, project: str, target: str) -> None:
        """Drop *target*, whose account no longer exists, from the roles.

        No rank is asked, even for the last supervisor: the project can then be claimed instead of staying locked.
        """
        target = ranks.normalize_name(target)
        path = self.path(project)
        with roles_file_lock(path):
            roles = self.read(project)
            if roles["legacy"] or target not in roles["members"]:
                return
            members = {name: role for name, role in roles["members"].items() if name != target}
            write_roles_file(path, {**roles, "members": members}, self._who(None))

        log.info("%s, account deleted, taken off %s", target, project)

    def claim_supervisor(self, project: str, user: str | None = None) -> Roles:
        """Become supervisor of a project that has none (old project, empty studio list)."""
        user = self._who(user)
        if not user:
            raise RoleError("Connecte-toi a ton compte pour devenir Supervisor")
        self._refuse_out_of_entry(project, user)

        path = self.path(project)
        with roles_file_lock(path):
            roles = self.read(project)
            current = ranks.supervisors(roles)
            if current:
                raise RoleError(f"{project} a deja un Supervisor ({', '.join(current)})")
            members = {**roles["members"], user: ranks.SUPERVISOR}
            write_roles_file(path, {**roles, "members": members}, user)

        log.warning("%s claimed supervisor of %s (project had none)", user, project)
        return self.read(project)

    def init_project(self, project: str, creator: str | None) -> None:
        """At project creation: the creator is its supervisor. No creator = claimable later."""
        name = ranks.normalize_name(creator)
        members = {name: ranks.SUPERVISOR} if name else {}
        roles: Roles = {"created_by": name or None, "members": members, "members_only": True}
        write_roles_file(self.path(project), roles, name or None)

    def summary(self, project: str, users: Iterable[str], user: str | None = None) -> dict[str, object]:
        """The artists of the project with their role, the others of the pipe (*users*), and the active user's rights.

        Body of GET /roles/{project}.
        """
        roles = self.read(project)
        pipe_artists = {ranks.normalize_name(name) for name in users}
        on_project = ranks.members_with(roles, pipe_artists)
        me = self._who(user)
        current_supervisors = ranks.supervisors(roles)
        return {
            "project": project,
            "roles": list(ranks.ROLES),
            "labels": ranks.LABELS,
            "default_role": ranks.DEFAULT_ROLE,
            "created_by": roles["created_by"],
            "legacy": roles["legacy"],
            "supervisors": current_supervisors,
            "can_claim": bool(me) and not current_supervisors,
            "me": {
                "user": me or None,
                "role": self.role_of(project, me, roles),
                "can": {action: self.can(project, action, me, roles) for action in ranks.ACTIONS},
            },
            "members": ranks.member_rows(roles, pipe_artists, me),
            "others": sorted(pipe_artists - set(on_project)),
            "note_fr": NOTE_FR,
        }

    def _who(self, user: str | None) -> str:
        return ranks.normalize_name(user if user is not None else self.active_user())

    def _refuse_out_of_entry(self, project: str, user: str) -> None:
        refused = self.entry_refusal(project, user)
        if refused:
            raise RoleError(refused)

    def _current(self, members: dict[str, str]) -> dict[str, str]:
        return ranks.under_current_names(members, self.current_name)
