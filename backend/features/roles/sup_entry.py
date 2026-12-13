# sup_entry.py - a supervisor enters any account without its password, on his project only.
#
# The local identity and the running entry are kept by accounts.local_identity; this module
# decides who may enter freely (his role is read from roles.json each time) and logs each
# entry in <project>/_flux_setup/sup_access.jsonl. An entry that cannot be logged does not
# happen: the password is asked instead.

from __future__ import annotations

import json
from datetime import datetime, timezone

from core.logger import get_logger
from features.accounts import api as accounts
from features.roles import project_roles
from utils import project_utils

log = get_logger(__name__)

JOURNAL_NAME = "sup_access.jsonl"


def _active_project() -> str | None:
    try:
        return project_utils.get_current_project() or None
    except (RuntimeError, OSError):
        return None


def identity_is_supervisor() -> bool:
    """True when the local identity supervises the active project (role read now)."""
    project = _active_project()
    identity = accounts.local_identity()
    if not project or not identity:
        return False
    try:
        return project_roles.role_of(project, identity) == project_roles.SUPERVISOR
    except (RuntimeError, OSError, ValueError) as exc:
        log.warning("cannot read the roles of %s: %s", project, exc)
        return False


def is_free_entry(target: str, is_supervisor: bool | None = None) -> bool:
    """True when *target* opens without a password: his own account, or a supervisor's entry."""
    if str(target or "").strip().upper() == accounts.local_identity():
        return True
    return identity_is_supervisor() if is_supervisor is None else is_supervisor


def _journal(project: str, action: str, by: str, user: str) -> None:
    path = project_roles.roles_path(project).parent / JOURNAL_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "action": action, "by": by, "user": user, "project": project}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def enter_without_password(target: str) -> bool:
    """Apply a free entry to *target*. False when its password must be checked instead."""
    target = str(target or "").strip().upper()
    identity = accounts.local_identity()
    if target == identity:
        entry = accounts.current_sup_entry()
        if entry is not None:
            try:
                _journal(entry["project"], "leave", identity, entry["user"])
            except OSError as exc:
                log.warning("sup access journal not written: %s", exc)
        accounts.set_local_identity(identity)
        return True
    if not identity_is_supervisor():
        return False
    project = _active_project()
    try:
        _journal(project, "enter", identity, target)
    except OSError as exc:
        log.error("sup access refused, journal not written: %s", exc)
        return False
    accounts.open_entry(project, target, identity)
    log.info("Supervisor %s entered the account of %s on %s", identity, target, project)
    return True
