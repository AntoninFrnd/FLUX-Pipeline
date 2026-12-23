"""Ranks of the artists on a project and the rules of who may do what (ADR 0064).

junior < artist < lead < supervisor. The creator of a project is its supervisor; anyone not listed is an artist.
A project created before roles (no roles.json) takes the studio's legacy supervisors.

Who is on a project: the artists with a role in its file. A project created before that rule ("members_only" absent)
has every artist of the pipe on it, until the first one is removed.

Who changes what: a lead sets junior / artist / lead on anyone who is not a supervisor; a supervisor sets anything,
demoting another supervisor (or themself) included. The last supervisor can never be demoted. A project without any
supervisor can be claimed once.

No departments (ADR 0085): who sees a TOOL page or a Team channel is the people or roles ticked on it. An old file's
"departments" key is ignored, then dropped by the next role change.

A guard against mistakes, not security: an account without a password can be picked by anyone, and roles.json sits in
the shared folder. Same trust model as the TD boxes of the Flows.
"""

from __future__ import annotations

from collections.abc import Iterable

from flux_roles.core.errors import RoleError
from flux_roles.core.ports import CurrentName, Roles

ROLES_FILE_NAME = "roles.json"
SCHEMA_VERSION = 1

JUNIOR = "junior"
ARTIST = "artist"
LEAD = "lead"
SUPERVISOR = "supervisor"
ROLES = (JUNIOR, ARTIST, LEAD, SUPERVISOR)
RANK = {role: position for position, role in enumerate(ROLES)}
DEFAULT_ROLE = ARTIST
LABELS = {JUNIOR: "Junior", ARTIST: "Artist", LEAD: "Lead", SUPERVISOR: "Supervisor"}

# Minimum role of each guarded action.
ACTIONS = {
    "edit_entity": ARTIST,  # archive, rename, edit a seq / shot record (range, casting...)
    "hard_delete": LEAD,  # permanent deletion (archives emptied)
    "farm_env": LEAD,  # locked farm environment screen (engine limits.config)
    "render_settings": LEAD,  # team render settings (render.json)
    "project_settings": LEAD,  # project.json, work profiles, studio environment
    "team_channels": LEAD,  # Team page: create / archive channels, call links, pinned messages
    "reset_password": LEAD,  # remove another artist's password
    "manage_roles": LEAD,  # junior / artist / lead (supervisors: see assignable_roles)
    "rename_accounts": LEAD,  # rename another artist from first / last name
    "manage_accounts": SUPERVISOR,  # delete another artist's account
    "delete_project": SUPERVISOR,
}

LEAD_ASSIGNABLE = (JUNIOR, ARTIST, LEAD)


def normalize_name(name: str | None) -> str:
    """Artist names are compared stripped and upper case."""
    return (name or "").strip().upper()


def clean_members(raw: object) -> dict[str, str]:
    """The members of a stored file, keeping only named artists with a known role."""
    if not isinstance(raw, dict):
        return {}

    members: dict[str, str] = {}
    for name, role in raw.items():  # pyright: ignore[reportUnknownVariableType] - stored JSON
        clean_name = normalize_name(str(name))  # pyright: ignore[reportUnknownArgumentType]
        if clean_name and role in RANK:
            members[clean_name] = str(role)  # pyright: ignore[reportUnknownArgumentType]
    return members


def under_current_names(members: dict[str, str], current_name: CurrentName) -> dict[str, str]:
    """*members* keyed by the current artist names (an artist can be renamed).

    A live name's own entry wins over the entry of an old name renamed into it. The file is not rewritten here: the
    next role change saves the current names.
    """
    renamed = {current_name(name): role for name, role in members.items() if current_name(name) != name}
    live = {name: role for name, role in members.items() if current_name(name) == name}
    return renamed | live


def role_in(roles: Roles, user: str) -> str:
    """Role of an already normalized *user* in *roles*: an unlisted artist is an artist."""
    return roles["members"].get(user, DEFAULT_ROLE)


def is_on_project(roles: Roles, user: str) -> bool:
    """True when an already normalized *user* works on the project of *roles*, and so sees it.

    A project without any supervisor stays open to all, or nobody could claim it.
    """
    return not roles["members_only"] or user in roles["members"] or not supervisors(roles)


def supervisors(roles: Roles) -> list[str]:
    """Names of the project's supervisors, sorted."""
    return sorted(name for name, role in roles["members"].items() if role == SUPERVISOR)


def has_rank(role: str | None, action: str) -> bool:
    """True when *role* reaches the minimum role of *action*; ValueError on an unknown action."""
    if action not in ACTIONS:
        raise ValueError(f"action inconnue '{action}'")
    return role is not None and RANK[role] >= RANK[ACTIONS[action]]


def assignable_roles(actor_role: str | None, target_role: str) -> tuple[str, ...]:
    """Roles the actor may give to a member who has *target_role* (empty: none)."""
    if actor_role == SUPERVISOR:
        return ROLES
    if actor_role == LEAD and target_role in LEAD_ASSIGNABLE:
        return LEAD_ASSIGNABLE
    return ()


def check_set_role(roles: Roles, actor: str, target: str, new_role: str) -> None:
    """Raise RoleError / ValueError when *actor* may not give *new_role* to *target*."""
    if new_role not in RANK:
        raise ValueError(f"Role inconnu : {new_role!r} ({', '.join(ROLES)})")
    if not actor:
        raise RoleError("Connecte-toi a ton compte pour changer un role")

    actor_role = role_in(roles, actor)
    target_role = role_in(roles, target)
    if new_role not in assignable_roles(actor_role, target_role):
        if actor_role not in (LEAD, SUPERVISOR):
            raise RoleError(f"Role Lead requis pour changer un role (tu es {LABELS[actor_role]})")
        raise RoleError("Un Lead ne peut pas changer le role d'un Supervisor ni nommer Supervisor")

    if target_role == SUPERVISOR and new_role != SUPERVISOR and supervisors(roles) == [target]:
        raise RoleError(f"{target} est le dernier Supervisor du projet : nomme un autre Supervisor d'abord")


def check_remove(roles: Roles, actor: str, target: str) -> None:
    """Raise RoleError when *actor* may not take *target* off the project."""
    if not actor:
        raise RoleError("Connecte-toi a ton compte pour retirer un artiste du projet")

    actor_role = role_in(roles, actor)
    if not has_rank(actor_role, "manage_roles"):
        raise RoleError(f"Role Lead requis pour retirer un artiste du projet (tu es {LABELS[actor_role]})")
    if not assignable_roles(actor_role, role_in(roles, target)):
        raise RoleError("Un Lead ne peut pas retirer un Supervisor du projet")
    if supervisors(roles) == [target]:
        raise RoleError(f"{target} est le dernier Supervisor du projet : nomme un autre Supervisor d'abord")


def members_with(roles: Roles, users: Iterable[str]) -> dict[str, str]:
    """{NAME: role} of everyone on the project, *users* being the artists of the pipe."""
    if roles["members_only"]:
        return dict(roles["members"])
    everyone = {normalize_name(user): DEFAULT_ROLE for user in users if normalize_name(user)}
    return everyone | roles["members"]


def member_rows(roles: Roles, users: Iterable[str], me: str) -> list[dict[str, object]]:
    """Every artist on the project, with the roles *me* may give them (none when nobody is logged in)."""
    my_role = role_in(roles, me) if me else None
    names = sorted(members_with(roles, users))
    last_supervisor = supervisors(roles)

    rows: list[dict[str, object]] = []
    for name in names:
        role = role_in(roles, name)
        # The last supervisor is never offered a lower role.
        options: list[str] = []
        for option in assignable_roles(my_role, role):
            if role == SUPERVISOR and option != SUPERVISOR and last_supervisor == [name]:
                continue

            options.append(option)
        rows.append(
            {
                "name": name,
                "role": role,
                "listed": name in roles["members"],
                "assignable": options if me else [],
                "removable": bool(options) and last_supervisor != [name],
            }
        )
    return rows
