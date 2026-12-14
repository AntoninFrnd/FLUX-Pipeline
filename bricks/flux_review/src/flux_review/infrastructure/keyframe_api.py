"""Client of the Keyframe Pro external API, checked on a real Keyframe Pro install (2026-10-08).

Licensed Keyframe Pro listens on 127.0.0.1:18181. Each message is a 10-character, right-aligned length header
followed by a JSON object {"cmd": ..., args}; the reply uses the same framing and carries {"success", "msg", ...}.
"initialize" must come first. In demo mode the server answers but refuses with "Keyframe Pro is not licensed".
"""

from __future__ import annotations

import contextlib
import json
import socket
from typing import cast

from flux_runtime.logs import get_logger

from flux_review.core.errors import KeyframeError

API_PORT = 18181
API_VERSION = "1.14.1"
HEADER_SIZE = 10
HOST = "127.0.0.1"

# One JSON object Keyframe sent back.
Reply = dict[str, object]

log = get_logger(__name__)


def port_open(port: int) -> bool:
    """True when something listens on *port* (Keyframe running with its API on)."""
    try:
        with socket.create_connection((HOST, port), timeout=0.4):
            return True
    except OSError:
        return False


def reply_child(reply: Reply, key: str) -> Reply:
    """The object *key* of *reply* (the {"id", "name"} of a timeline, folder or source)."""
    child = reply.get(key)
    if not isinstance(child, dict):
        raise KeyframeError("api_error", f"Keyframe Pro : réponse sans {key}")

    return cast(Reply, child)


class KeyframeClient:
    """One connection to the external API."""

    def __init__(self, port: int, timeout: float = 5.0) -> None:
        self._port = port
        self._timeout = timeout
        self._socket: socket.socket | None = None

    def connect(self) -> bool:
        """Open the connection; False when nobody answers."""
        try:
            self._socket = socket.create_connection((HOST, self._port), timeout=self._timeout)
        except OSError:
            self._socket = None
            return False

        return True

    def close(self) -> None:
        """Close the connection; a socket already gone is fine."""
        if self._socket is not None:
            with contextlib.suppress(OSError):
                self._socket.close()

        self._socket = None

    def initialize(self) -> str:
        """Open the API session: 'ready', 'not_licensed' or 'error' (the reason is logged)."""
        try:
            reply = self.send({"cmd": "initialize", "api_version": API_VERSION})
        except (OSError, ValueError) as exc:
            log.warning("Keyframe initialize failed: %s", exc)
            return "error"

        if reply.get("success") and reply.get("result") == 0:
            return "ready"

        message = str(reply.get("msg", ""))
        log.info("Keyframe initialize refused: %s", message)
        return "not_licensed" if "licens" in message.lower() else "error"

    def call(self, command: str, **arguments: object) -> Reply:
        """Send *command*; raises KeyframeError('api_error') when Keyframe refuses it."""
        reply = self.send({"cmd": command, **arguments})
        if not reply.get("success"):
            raise KeyframeError("api_error", f"Keyframe Pro : {command} refusé ({reply.get('msg', '?')})")

        return reply

    def send(self, message: dict[str, object]) -> Reply:
        """Send one framed message and read the framed reply; raises OSError or ValueError on a broken link."""
        if self._socket is None:
            raise ConnectionError("Keyframe Pro is not connected")

        body = json.dumps(message).encode("utf-8")
        self._socket.sendall(f"{len(body):{HEADER_SIZE}d}".encode("ascii") + body)

        size = int(self._read(HEADER_SIZE).decode("ascii").strip())
        reply: object = json.loads(self._read(size).decode("utf-8"))
        if not isinstance(reply, dict):
            return {"success": False, "msg": "invalid reply"}

        return cast(Reply, reply)

    def _read(self, size: int) -> bytes:
        # recv may return less than asked: read until the whole frame is in.
        assert self._socket is not None
        received = b""
        while len(received) < size:
            chunk = self._socket.recv(size - len(received))
            if not chunk:
                raise ConnectionError("Keyframe Pro closed the connection")
            received += chunk

        return received
