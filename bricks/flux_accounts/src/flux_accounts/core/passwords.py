"""The optional artist password: a safeguard, not a security boundary.

Anyone with write access to the shared artist records can delete the hash, so this only stops an artist from picking
someone else in the login list. Stored as salted scrypt (stdlib), never the password itself. Nothing here logs a
password or a hash.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any, cast

PASSWORD_KEY = "password"
MIN_LENGTH = 4
MAX_LENGTH = 256

# {"algo", "n", "r", "p", "salt", "hash"}: salt and hash in hex.
PasswordRecord = dict[str, Any]

_ALGORITHM = "scrypt"
# OWASP minimum, about 134 MB per check.
_COST, _BLOCK_SIZE, _PARALLELISM = 2**17, 8, 1
# Bounds of a hand-edited record, so a check never asks for unbounded memory.
_MAX_COST, _MAX_BLOCK_SIZE, _MAX_PARALLELISM = 2**17, 16, 4
# scrypt needs 128 * n * r bytes: covers the bounds above.
_MAX_MEMORY = 320 * 1024 * 1024
_SALT_BYTES = 16
_KEY_BYTES = 32


def hash_password(password: str) -> PasswordRecord:
    """The salted scrypt record of *password*."""
    salt = os.urandom(_SALT_BYTES)
    digest = _scrypt(password, salt, _COST, _BLOCK_SIZE, _PARALLELISM, _KEY_BYTES)
    return {
        "algo": _ALGORITHM,
        "n": _COST,
        "r": _BLOCK_SIZE,
        "p": _PARALLELISM,
        "salt": salt.hex(),
        "hash": digest.hex(),
    }


def verify_password(password: str, record: object) -> bool:
    """True when *password* matches *record*; False for any malformed record."""
    if not isinstance(record, dict):
        return False
    fields = cast("dict[str, Any]", record)
    if fields.get("algo") != _ALGORITHM:
        return False

    try:
        salt = bytes.fromhex(str(fields["salt"]))
        expected = bytes.fromhex(str(fields["hash"]))
        cost, block_size, parallelism = int(fields["n"]), int(fields["r"]), int(fields["p"])
    except (KeyError, TypeError, ValueError):
        return False

    within_bounds = 1 < cost <= _MAX_COST and 0 < block_size <= _MAX_BLOCK_SIZE and 0 < parallelism <= _MAX_PARALLELISM
    if not expected or not within_bounds:
        return False

    try:
        digest = _scrypt(password, salt, cost, block_size, parallelism, len(expected))
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(digest, expected)


def validate_new_password(password: str) -> None:
    """Raise ValueError when *password* is too short or too long."""
    if len(password) < MIN_LENGTH:
        raise ValueError(f"Mot de passe trop court ({MIN_LENGTH} caractères minimum).")
    if len(password) > MAX_LENGTH:
        raise ValueError("Mot de passe trop long.")


def record_in(user_data: dict[str, Any]) -> PasswordRecord | None:
    """The password record stored in an artist's data, or None when there is none."""
    record = user_data.get(PASSWORD_KEY)
    if not isinstance(record, dict):
        return None
    fields = cast("PasswordRecord", record)
    return fields if fields.get("hash") else None


def is_weaker_than_current(record: PasswordRecord) -> bool:
    """True when *record* was hashed with a lower cost than new passwords get."""
    return int(record.get("n", 0)) < _COST


def fingerprint(record: PasswordRecord) -> str:
    """A short digest of *record*: a new or reset password (new salt) gives another one."""
    return hashlib.sha256(f"{record.get('salt')}:{record.get('hash')}".encode()).hexdigest()[:32]


def _scrypt(password: str, salt: bytes, cost: int, block_size: int, parallelism: int, length: int) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=cost,
        r=block_size,
        p=parallelism,
        maxmem=_MAX_MEMORY,
        dklen=length,
    )
