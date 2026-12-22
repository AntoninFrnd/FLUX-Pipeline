"""The Discord bot token of each project, kept on the PC that hosts the bot (ADR 0073).

Never in the shared folder: with the token anyone reads every private message the bot sent. One JSON file
{project: base64(DPAPI blob)}, encrypted with Windows DPAPI for the current Windows account (another account or
another PC cannot decrypt). Other OS: refused (FLUX targets Windows today).
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

from flux_runtime.files import retry_refused
from flux_runtime.logs import get_logger

from flux_notify.core.json_shapes import entry

log = get_logger(__name__)

_lock = threading.Lock()
_NO_UI = 0x1


class SecretError(RuntimeError):
    """The token cannot be encrypted or decrypted on this PC."""


class TokenVault:
    """The bot tokens of this PC, in one file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def save(self, project: str, token: str) -> None:
        """Encrypt and store the token of *project*. Raises SecretError off Windows, OSError when unwritable."""
        with _lock:
            data = self._load()
            data[project] = protect(token)
            self._save(data)

    def load(self, project: str) -> str:
        """The token of *project* on this PC, '' when this PC does not host its bot."""
        value = self._load().get(project)
        if not value:
            return ""
        try:
            return unprotect(str(value))
        except (SecretError, ValueError) as exc:
            log.warning("discord bot token of %s unreadable on this PC: %s", project, exc)
            return ""

    def delete(self, project: str) -> None:
        """Forget the token of *project*."""
        with _lock:
            data = self._load()
            if data.pop(project, None) is not None:
                self._save(data)

    def projects(self) -> list[str]:
        """The projects whose token is on this PC."""
        return sorted(self._load())

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return entry(data)

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        retry_refused(lambda: os.replace(temporary, self.path))


def protect(text: str) -> str:
    """*text* encrypted for this Windows account, base64."""
    return base64.b64encode(_dpapi(text.encode("utf-8"), protect=True)).decode("ascii")


def unprotect(value: str) -> str:
    """The text of a value made by protect(). Raises SecretError or ValueError."""
    try:
        blob = base64.b64decode(value)
    except binascii.Error as exc:
        raise ValueError("jeton illisible") from exc
    return _dpapi(blob, protect=False).decode("utf-8")


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    if sys.platform != "win32":
        raise SecretError("Le bot Discord n'est hebergeable que sous Windows pour l'instant")
    windll: Any = getattr(ctypes, "windll")  # noqa: B009 - Windows only, absent from the stubs elsewhere
    buffer = ctypes.create_string_buffer(data, len(data))
    blob_in = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    crypt32 = windll.crypt32
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = function(ctypes.byref(blob_in), None, None, None, None, _NO_UI, ctypes.byref(blob_out))
    if not ok:
        raise SecretError("Chiffrement Windows (DPAPI) impossible")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        windll.kernel32.LocalFree(blob_out.pbData)
