"""The optional password of each artist, and "remember me on this PC".

The workstation's prefs keep, per artist, a fingerprint of the password record. A new or reset password has a new
salt, so the fingerprint no longer matches and the password is asked again.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import cast

from flux_runtime.logs import get_logger

from flux_accounts.core.passwords import (
    PASSWORD_KEY,
    fingerprint,
    hash_password,
    is_weaker_than_current,
    record_in,
    validate_new_password,
    verify_password,
)
from flux_accounts.core.ports import MachinePrefs, UserRecords

log = get_logger(__name__)

REMEMBERED_KEY = "remembered_users"


@dataclass(frozen=True)
class Passwords:
    """Set, check and remember the artists' passwords."""

    records: UserRecords
    prefs: MachinePrefs

    def has_password(self, user: str) -> bool:
        """True when *user* set a password."""
        return record_in(self.records.read(user)) is not None

    def check_password(self, user: str, password: str | None) -> bool:
        """True when *user* has no password, or *password* matches it."""
        record = record_in(self.records.read(user))
        if record is None:
            return True
        return verify_password(password or "", record)

    def can_enter(self, user: str, password: str | None) -> bool:
        """True when *user* has no password, is remembered on this PC, or *password* matches."""
        if not self.has_password(user) or self.is_remembered(user):
            return True
        if not self.check_password(user, password):
            return False

        self._upgrade_hash(user, password or "")
        return True

    def set_password(self, user: str, password: str | None) -> bool:
        """Set (or remove, when empty) the password of *user*; returns has_password. ValueError, OSError."""
        data = self.records.read(user)
        if password:
            validate_new_password(password)
            data[PASSWORD_KEY] = hash_password(password)
        else:
            data.pop(PASSWORD_KEY, None)

        if not self.records.write(user, data):
            raise OSError(f"cannot write user settings for '{user}'")
        return bool(password)

    def remember_on_this_pc(self, user: str) -> None:
        """Do not ask *user*'s password again on this workstation, until it changes."""
        record = record_in(self.records.read(user))
        remembered = self._remembered()
        if record is None:
            remembered.pop(user, None)
        else:
            remembered[user] = fingerprint(record)
        self.prefs.set(REMEMBERED_KEY, remembered)

    def forget_on_this_pc(self, user: str) -> None:
        """Ask *user*'s password again on this workstation."""
        remembered = self._remembered()
        if remembered.pop(user, None) is not None:
            self.prefs.set(REMEMBERED_KEY, remembered)

    def is_remembered(self, user: str) -> bool:
        """True when this workstation remembers *user*'s current password."""
        record = record_in(self.records.read(user))
        if record is None:
            return False
        return hmac.compare_digest(self._remembered().get(user, ""), fingerprint(record))

    def _remembered(self) -> dict[str, str]:
        stored = self.prefs.get(REMEMBERED_KEY)
        if not isinstance(stored, dict):
            return {}
        remembered = cast("dict[object, object]", stored)
        return {str(user): str(digest) for user, digest in remembered.items()}

    def _upgrade_hash(self, user: str, password: str) -> None:
        # A record weaker than the current cost is re-hashed after a verified password. Its new salt changes the
        # "remember" fingerprint, so a PC that remembered this artist asks once more. A failed write only delays it.
        data = self.records.read(user)
        record = record_in(data)
        if record is None or not is_weaker_than_current(record):
            return

        data[PASSWORD_KEY] = hash_password(password)
        if not self.records.write(user, data):
            log.warning("password hash of '%s' not upgraded: user settings not writable", user)
