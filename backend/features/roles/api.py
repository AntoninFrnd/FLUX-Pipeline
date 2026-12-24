"""Public door of roles: the only module other code imports from features.roles.

The engine is the flux_roles brick (bricks/flux_roles): per-project ranks (junior, artist, lead, supervisor), the
actions each rank may do, and the supervisor's password-free entry into another artist's account. This door plugs into
it what only the FLUX backend knows: the project setup folder that holds roles.json, the active user of the local
config, the studio's legacy supervisors, the account aliases (renamed artists), the accounts' local identity and
supervisor entry, the artist name rule, and the active project.

The services are built at each call, so a test that patches core.paths, core.config or the accounts is followed.
append_journal_line is imported here and passed at call time, so a test patches the door, never a brick module.
The function names are the ones callers used before the brick existed.
"""

from __future__ import annotations

from pathlib import Path

from core import config, paths, studio_config
from core.project_setup import setup_path
from flux_roles import (
    ACCESS_JOURNAL_NAME,
    ARTIST,
    LEAD,
    ROLES,
    ROLES_FILE_NAME,
    SUPERVISOR,
    CurrentName,
    Entry,
    ProjectRoles,
    RoleError,
    Roles,
    SupervisorEntry,
    append_journal_line,
    supervisors,
)
from flux_runtime.logs import get_logger
from utils import project_utils
from utils.user_utils import is_valid_user_name

from features.accounts import api as accounts

__all__ = [
    "ACCESS_JOURNAL_NAME",
    "ARTIST",
    "LEAD",
    "ROLES",
    "SUPERVISOR",
    "RoleError",
    "can",
    "claim_supervisor",
    "enter_without_password",
    "forget_artist",
    "identity_is_supervisor",
    "init_project_roles",
    "is_free_entry",
    "is_lead",
    "is_on_project",
    "may_act",
    "people_of",
    "read_roles",
    "remove_from_project",
    "require",
    "role_of",
    "roles_path",
    "set_role",
    "summary",
    "supervisors",
    "visible_projects",
]

log = get_logger(__name__)


def roles_path(project: str) -> Path:
    """The roles.json of *project*; raises RuntimeError while FLUX has no root."""
    return setup_path(paths.get_project_path(project), ROLES_FILE_NAME)


def read_roles(project: str) -> Roles:
    """{created_by, members {NAME: role}, members_only, legacy} under the current names. Never raises."""
    return _roles().read(project)


def is_on_project(project: str) -> bool:
    """True when the active user works on *project*, so sees it; a supervisor's entry shows its own project."""
    entry = accounts.current_sup_entry()
    if entry and entry["project"] == project:
        return True
    return _roles().is_on_project(project)


def visible_projects(names: list[str]) -> list[str]:
    """The projects of *names* the active user is on."""
    return [name for name in names if is_on_project(name)]


def people_of(project: str, users: list[str]) -> list[str]:
    """The artists on *project*, *users* being the artists of the pipe."""
    return _roles().people(project, users)


def role_of(project: str, user: str | None, roles: Roles | None = None) -> str | None:
    """Role of *user* on the project, None without a user."""
    return _roles().role_of(project, user, roles)


def can(project: str, action: str, user: str | None = None, roles: Roles | None = None) -> bool:
    """True when *user* (default: the active user) may do *action* on the project."""
    return _roles().can(project, action, user, roles)


def require(project: str, action: str, user: str | None = None) -> None:
    """Raise RoleError when *user* (default: the active user) may not do *action*."""
    _roles().require(project, action, user)


def may_act(project: str) -> bool:
    """False without an active user, or when they entered an account for another project only."""
    user = config.get_current_user() or ""
    return bool(user) and not accounts.sup_entry_refusal(project, user)


def is_lead(project: str) -> bool:
    """True when the active user is a lead or a supervisor of the project."""
    return role_of(project, config.get_current_user()) in (LEAD, SUPERVISOR)


def set_role(project: str, target: str, new_role: str, actor: str | None = None) -> Roles:
    """Give *new_role* to *target* (as *actor*, default the active user). Returns read_roles()."""
    roles = _roles().set_role(project, target, new_role, actor)
    _give_free_space(project, target)
    return roles


def remove_from_project(project: str, target: str, users: list[str]) -> Roles:
    """Take *target* off the project; *users* are the artists of the pipe. Their files stay."""
    return _roles().remove(project, target, users)


def forget_artist(user: str) -> None:
    """Take a deleted account off every project; a project that cannot be written is logged and keeps the name."""
    for project in project_utils.list_projects():
        try:
            _roles().forget(project, user)
        except OSError as exc:
            log.warning("%s not taken off %s: %s", user, project, exc)


def claim_supervisor(project: str, user: str | None = None) -> Roles:
    """Become supervisor of a project that has none (old project, empty studio list)."""
    return _roles().claim_supervisor(project, user)


def init_project_roles(project: str, creator: str | None) -> None:
    """At project creation: the creator is its supervisor. No user = claimable later."""
    _roles().init_project(project, creator)
    if creator:
        _give_free_space(project, creator)


def summary(project: str, users: list[str], user: str | None = None) -> dict[str, object]:
    """Body of GET /roles/{project}: its artists with their role, the others, what the active user can do."""
    return _roles().summary(project, users, user)


def identity_is_supervisor() -> bool:
    """True when the local identity supervises the active project (role read now)."""
    return _entries().identity_is_supervisor()


def is_free_entry(target: str, is_supervisor: bool | None = None) -> bool:
    """True when *target* opens without a password: one's own account, or a supervisor's entry."""
    return _entries().is_free_entry(target, is_supervisor)


def enter_without_password(target: str) -> bool:
    """Apply a free entry to *target*. False when its password must be checked instead."""
    return _entries().enter_without_password(target)


def _give_free_space(project: str, user: str) -> None:
    # The folder manager loads on use: the bot reads roles without it.
    from features.folder_manager.api import ensure_artist_folders  # noqa: PLC0415

    ensure_artist_folders(paths.get_project_path(project), [_current_name()(user.strip().upper())])


def _roles() -> ProjectRoles:
    return ProjectRoles(
        location=roles_path,
        active_user=config.get_current_user,
        legacy_supervisors=studio_config.legacy_supervisors,
        current_name=_current_name(),
        entry_refusal=accounts.sup_entry_refusal,
        valid_name=is_valid_user_name,
    )


def _entries() -> SupervisorEntry:
    return SupervisorEntry(
        roles=_roles(),
        identities=_AccountIdentities(),
        active_project=_active_project,
        write_journal=append_journal_line,
    )


def _current_name() -> CurrentName:
    # The aliases are read once per call; without them, names stay as written.
    try:
        aliases = accounts.load_aliases()
    except (OSError, RuntimeError):
        return _same_name

    def current_name(name: str) -> str:
        return str(accounts.resolve_user(name, aliases))

    return current_name


def _same_name(name: str) -> str:
    return name


def _active_project() -> str | None:
    try:
        return project_utils.get_current_project() or None
    except (RuntimeError, OSError):
        return None


class _AccountIdentities:
    """The accounts' local identity and supervisor entry, read at each call."""

    def local_identity(self) -> str:
        return accounts.local_identity()

    def set_local_identity(self, user: str) -> None:
        accounts.set_local_identity(user)

    def current_entry(self) -> Entry | None:
        return accounts.current_sup_entry()

    def open_entry(self, project: str, user: str, by: str) -> None:
        accounts.open_entry(project, user, by)
