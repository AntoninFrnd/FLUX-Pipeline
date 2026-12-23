"""Public door of accounts: the only module other code imports from features.accounts.

The engine is the flux_accounts brick (bricks/flux_accounts): the artist identifier built from first + last name, the
optional password, the aliases kept after a rename, and the local identity of this workstation (including a
supervisor's entry into another account). This door plugs into it what only the FLUX backend knows: the user_spec/<name>
folders and their User.json, the alias table in config/, the artist name rule, the per-machine config and the active
user, which follows a rename here.

The services are built at each call, so a test that patches core.paths or core.config is followed. The function names
are the ones callers used before the brick existed; names that read vaguely out of their module get a plain one
(refusal -> sup_entry_refusal, forget -> forget_local_identity).
"""

from __future__ import annotations

from pathlib import Path
from typing import TypeVar

from core import config, paths
from core.constants import CONFIG_DIR
from flux_accounts import (
    FIRST_NAME_KEY,
    LAST_NAME_KEY,
    PASSWORD_KEY,
    AccountError,
    Aliases,
    AliasTable,
    ArtistRename,
    Entry,
    LocalIdentity,
    Passwords,
    Profile,
    Profiles,
    UserData,
    validate_new_password,
)
from utils import user_utils

__all__ = [
    "FIRST_NAME_KEY",
    "LAST_NAME_KEY",
    "PASSWORD_KEY",
    "AccountError",
    "alias_etag",
    "can_enter",
    "check_password",
    "current_sup_entry",
    "follow_rename",
    "forget_local_identity",
    "forget_on_this_pc",
    "id_for_rename",
    "is_retired_name",
    "load_aliases",
    "local_identity",
    "new_user_id",
    "open_entry",
    "read_profile",
    "remember_on_this_pc",
    "rename_user",
    "resolve_user",
    "same_user",
    "set_local_identity",
    "set_password",
    "sup_entry_refusal",
    "validate_new_password",
    "write_profile",
]

ALIASES_FILE_NAME = "user_aliases.json"

Stored = TypeVar("Stored")


# ── Aliases: renamed artists ──────────────────────────────────────────────────


def load_aliases() -> AliasTable:
    """{OLD: CURRENT}; {} while FLUX has no root or the file does not exist."""
    return _aliases().table()


def resolve_user(name: Stored, aliases: AliasTable | None = None) -> Stored | str:
    """The current name of *name*; pass *aliases* (from load_aliases) when resolving many names in a loop."""
    return _aliases().resolve_user(name, aliases)


def same_user(first: object, second: object, aliases: AliasTable | None = None) -> bool:
    """True when *first* and *second* are the same artist (case ignored, renames followed)."""
    return _aliases().same_user(first, second, aliases)


def is_retired_name(name: str) -> bool:
    """True when *name* belonged to an artist who was renamed since."""
    return _aliases().is_retired_name(name)


def follow_rename(name: str | None) -> str | None:
    """A user saved on this workstation, renamed on another one: the new name."""
    return _aliases().follow_rename(name)


def alias_etag(etag: str | None) -> str | None:
    """*etag* extended with the alias table's token, so a rename invalidates a 304."""
    if not etag:
        return etag
    token = _aliases().token()
    if not token:
        return etag
    if etag.endswith('"'):
        return f'{etag[:-1]}-a{token}"'
    return f"{etag}-a{token}"


# ── Identifiers and profiles ──────────────────────────────────────────────────


def new_user_id(first_name: str, last_name: str) -> str:
    """The identifier a new artist gets, built from the first and last name; ValueError without usable letters."""
    return _profiles().new_user_id(first_name, last_name)


def id_for_rename(first_name: str, last_name: str, current: str) -> str:
    """The identifier artist *current* gets when renamed to *first_name* *last_name*."""
    return _profiles().id_for_rename(first_name, last_name, current)


def read_profile(user: str) -> Profile:
    """{id, first_name, last_name, has_password} of *user*."""
    return _profiles().read(user)


def write_profile(user: str, first_name: object, last_name: object) -> Profile:
    """Store the display first and last name of *user*; OSError when not written."""
    return _profiles().write(user, first_name, last_name)


# ── Passwords ─────────────────────────────────────────────────────────────────


def set_password(user: str, password: str | None) -> bool:
    """Set (or remove, when empty) the password of *user*; returns has_password."""
    return _passwords().set_password(user, password)


def check_password(user: str, password: str | None) -> bool:
    """True when *user* has no password, or *password* matches it."""
    return _passwords().check_password(user, password)


def can_enter(user: str, password: str | None) -> bool:
    """True when *user* has no password, is remembered on this PC, or *password* matches."""
    return _passwords().can_enter(user, password)


def remember_on_this_pc(user: str) -> None:
    """Do not ask *user*'s password again on this workstation, until it changes."""
    _passwords().remember_on_this_pc(user)


def forget_on_this_pc(user: str) -> None:
    """Ask *user*'s password again on this workstation."""
    _passwords().forget_on_this_pc(user)


# ── Local identity and supervisor entry ───────────────────────────────────────


def local_identity() -> str:
    """Who authenticated on this workstation; the active user when nobody did yet."""
    return _identity().local_identity()


def set_local_identity(user: str) -> None:
    """*user* authenticated here: no entry is left."""
    _identity().set_local_identity(user)


def open_entry(project: str, user: str, by: str) -> None:
    """*by* (the local identity) now acts as *user* on *project* only."""
    _identity().open_entry(project, user, by)


def forget_local_identity() -> None:
    """First launch: nothing from a previous install may grant an access."""
    _identity().forget()


def current_sup_entry() -> Entry | None:
    """The running supervisor entry {project, user, by}, or None."""
    return _identity().current_entry()


def sup_entry_refusal(project_name: str | None = None, user: str | None = None) -> str | None:
    """Why the running entry forbids acting outside its project; None when it does not."""
    return _identity().refusal(project_name, user)


# ── Rename ────────────────────────────────────────────────────────────────────


def rename_user(old: str, new: str) -> str:
    """Rename artist *old* to *new* (user_spec/ folder, alias, this workstation, the active user); AccountError."""
    renames = ArtistRename(
        records=_UserFolders(),
        aliases=_aliases(),
        identity=_identity(),
        valid_name=user_utils.is_valid_user_name,
    )
    message = renames.rename(old, new)

    old_name, new_name = old.strip().upper(), new.strip().upper()
    if config.get_current_user() == old_name:
        config.set_current_user(new_name)
        config.set("username", new_name)
        # Frozen: config.json (bootstrap) is a separate file from the prefs.
        paths.set_config_username(new_name)
    return message


# ── Wiring ────────────────────────────────────────────────────────────────────


def _aliases() -> Aliases:
    return Aliases(location=_aliases_path, records=_UserFolders())


def _profiles() -> Profiles:
    return Profiles(records=_UserFolders(), aliases=_aliases())


def _passwords() -> Passwords:
    return Passwords(records=_UserFolders(), prefs=_ConfigPrefs())


def _identity() -> LocalIdentity:
    return LocalIdentity(
        prefs=_ConfigPrefs(),
        active_user=config.get_current_user,
        aliases=_aliases(),
        records=_UserFolders(),
    )


def _aliases_path() -> Path:
    # In config/, reached from the users folder: a test or tool that points the users elsewhere never touches the
    # real workspace's table.
    return paths.get_users_dir().parent / CONFIG_DIR / ALIASES_FILE_NAME


class _UserFolders:
    """FLUX_ROOT/user_spec/<name>/ and its UserSettings/User.json, read at each call."""

    def names(self) -> list[str]:
        return user_utils.list_users()

    def exists(self, name: str) -> bool:
        return user_utils.user_exists(name)

    def read(self, name: str) -> UserData:
        return user_utils.read_user_data(name)

    def write(self, name: str, data: UserData) -> bool:
        return user_utils.write_user_data(name, data)

    def rename(self, old: str, new: str) -> None:
        paths.get_user_dir(old).rename(paths.get_user_dir(new))


class _ConfigPrefs:
    """The per-machine config of FLUX, read at each call."""

    def get(self, key: str) -> object:
        return config.get(key)

    def set(self, key: str, value: object) -> None:
        config.set(key, value)
