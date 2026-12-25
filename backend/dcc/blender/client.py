"""Talks to the FLUX bridge running inside Blender (blender_bridge.py)."""

from __future__ import annotations

from typing import Any

from core.constants import DCC_PORTS
from core.dcc_instances import get_active_port

from dcc.json_bridge import send_json_line

_HOST = "127.0.0.1"
_PING_TIMEOUT_S = 2.0


class BlenderClient:
    """One running Blender: *port*, else the one chosen in the launcher, else the first opened."""

    def __init__(self, port: int | None = None) -> None:
        self.port = port or get_active_port("Blender") or DCC_PORTS["Blender"]

    def ping(self) -> dict[str, Any]:
        """{"ok", "version"} when the bridge listens."""
        return self.verb({"action": "ping"}, _PING_TIMEOUT_S)

    def verb(self, payload: dict[str, Any], timeout: float = 600.0) -> dict[str, Any]:
        """Send one action, {"ok", "error"}."""
        return send_json_line(_HOST, self.port, payload, timeout)
