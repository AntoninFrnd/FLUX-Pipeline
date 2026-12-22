"""
FLUX — ZBrush TCP socket client.
Communicates with the FLUX bridge plugin running inside ZBrush (port 9876).

Protocol: newline-delimited JSON over TCP.
  send: {"action": "ping", ...}  + newline
  recv: {"status": "ok", ...}    + newline

Usage:
    from dcc.zbrush.client import zbrush_client
    if zbrush_client.ping().get("ok"):
        zbrush_client.export_obj("C:/out/mesh.obj", {})
"""

from __future__ import annotations

from typing import Any

from dcc.json_bridge import send_json_line

ZBRUSH_BRIDGE_PORT = 9876
ZBRUSH_BRIDGE_HOST = "127.0.0.1"
# A heavy sculpt can take a while to write: exports must not time out at 10 s.
_EXPORT_TIMEOUT_S = 120.0


class ZBrushClient:
    """Sync TCP socket client for the FLUX ZBrush bridge plugin."""

    def __init__(self, host: str = ZBRUSH_BRIDGE_HOST, port: int = ZBRUSH_BRIDGE_PORT) -> None:
        self.host = host
        self.port = port

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    def ping(self) -> dict[str, Any]:
        """Alive check. Returns {"ok": True, "version": "ZBrush 2026"} or {"error": ...}."""
        return self._send({"action": "ping"}, timeout=2.0)

    def is_connected(self) -> bool:
        return self.ping().get("ok", False) is True

    # ------------------------------------------------------------------
    # Mesh info
    # ------------------------------------------------------------------

    def get_mesh_info(self) -> dict[str, Any]:
        """Return basic mesh metadata (point/poly count) from the active tool."""
        return self._send({"action": "get_mesh_info"})

    # ------------------------------------------------------------------
    # Export actions
    # ------------------------------------------------------------------

    def export_ztl(self, path: str) -> dict[str, Any]:
        """Save active tool as ZTL to *path*."""
        return self._send({"action": "export_ztl", "path": path}, timeout=_EXPORT_TIMEOUT_S)

    def export_obj(self, path: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        """Export active tool as OBJ to *path* with optional export options."""
        return self._send({"action": "export_obj", "path": path, "options": options or {}}, timeout=_EXPORT_TIMEOUT_S)

    def export_fbx(self, path: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        """Export active tool as FBX to *path* with optional export options."""
        return self._send({"action": "export_fbx", "path": path, "options": options or {}}, timeout=_EXPORT_TIMEOUT_S)

    def stop(self) -> dict[str, Any]:
        """Send stop command to release ZBrush from the freeze loop."""
        return self._send({"action": "stop"})

    def cancel(self) -> dict[str, Any]:
        """Send cancel command — same effect as stop but with a shorter timeout.
        Used for user-initiated cancels so the UI doesn't hang if ZBrush isn't frozen."""
        return self._send({"action": "cancel"}, timeout=3.0)

    def release(self, timeout: float = 3.0) -> dict[str, Any]:
        """Force-release ZBrush from the freeze loop by sending 'stop'.

        Used by the user-initiated cancel and by the app-close release hook. Sends
        'stop' (breaks the freeze immediately) with a short timeout so the caller
        never hangs when ZBrush is closed or not frozen (the bridge acks stop when
        idle). Idempotent: safe to call repeatedly."""
        return self._send({"action": "stop"}, timeout=timeout)

    # ------------------------------------------------------------------
    # Low-level
    # ------------------------------------------------------------------

    def verb(self, payload: dict[str, Any], timeout: float = 600.0) -> dict[str, Any]:
        """Flows "bridge+" verbs (open, save, save_as, import, run; P6b step 9). Served only
        while ZBrush waits for FLUX (Export FLUX clicked); "Unknown action" = old bridge."""
        return self._send(dict(payload), timeout=timeout)

    def _send(self, payload: dict[str, Any], timeout: float = 10.0) -> dict[str, Any]:
        """Send a JSON command and receive the JSON response (newline-framed)."""
        return send_json_line(self.host, self.port, payload, timeout, protocol_error_prefix="Protocol error: ")


# Module-level singleton
zbrush_client = ZBrushClient()
