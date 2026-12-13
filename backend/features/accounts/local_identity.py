# local_identity.py - who authenticated on this machine, and the account entry in progress.
#
# Two names on a machine: the active user (whose rights apply) and the local identity (who
# really authenticated here, in the per-machine prefs). A supervisor of the active project
# may enter another account (roles.sup_entry decides and logs it): the active user changes,
# the identity does not, and the entry {project, user, by} is kept here.
#
# While an entry runs, nothing may act outside its project (refusal). A safeguard like the
# password itself (ADR 0065, 0087): the prefs and the shared files can be edited by hand.

from __future__ import annotations

from typing import Any

from core import config
from features.accounts.aliases import follow_rename
from utils import user_utils

IDENTITY_KEY = "local_identity"
ENTRY_KEY = "sup_entry"


def _norm(name: object) -> str:
    return str(name or "").strip().upper()


def local_identity() -> str:
    """Who authenticated on this machine; before this feature, the active user."""
    stored = follow_rename(_norm(config.get(IDENTITY_KEY)))
    if stored and user_utils.user_exists(stored):
        return stored
    return _norm(config.get_current_user())


def set_local_identity(user: str) -> None:
    """*user* authenticated here (password, or an account without one): no entry is left."""
    config.set(IDENTITY_KEY, _norm(user))
    config.set(ENTRY_KEY, None)


def open_entry(project: str, user: str, by: str) -> None:
    """*by* (the local identity) now acts as *user* on *project* only."""
    config.set(IDENTITY_KEY, _norm(by))
    config.set(ENTRY_KEY, {"project": project, "user": _norm(user), "by": _norm(by)})


def forget() -> None:
    """First launch: nothing from a previous install may grant an access."""
    config.set(IDENTITY_KEY, None)
    config.set(ENTRY_KEY, None)


def current_entry() -> dict[str, Any] | None:
    """The running entry {project, user, by}, None when the active user is his own."""
    try:
        entry = config.get(ENTRY_KEY)
        active = _norm(config.get_current_user())
    except (RuntimeError, OSError):
        return None
    if not isinstance(entry, dict) or not entry.get("project") or _norm(entry.get("user")) != active:
        return None
    return {"project": str(entry["project"]), "user": active, "by": _norm(entry.get("by"))}


def refusal(project_name: str | None = None, user: str | None = None) -> str | None:
    """Why the running entry forbids acting outside its project, None when it does not."""
    entry = current_entry()
    if entry is None or (user is not None and _norm(user) != entry["user"]):
        return None
    if project_name is not None and project_name == entry["project"]:
        return None
    return (f"Compte de {entry['user']} ouvert par {entry['by']} pour le projet {entry['project']} "
            "seulement : reviens sur ton compte d'abord.")


def follow_user_rename(old: str, new: str) -> None:
    """An artist was renamed on this machine: the identity and the entry follow."""
    if _norm(config.get(IDENTITY_KEY)) == old:
        config.set(IDENTITY_KEY, new)
    entry = config.get(ENTRY_KEY)
    if isinstance(entry, dict):
        patched = {**entry,
                   "user": new if _norm(entry.get("user")) == old else entry.get("user"),
                   "by": new if _norm(entry.get("by")) == old else entry.get("by")}
        if patched != entry:
            config.set(ENTRY_KEY, patched)
