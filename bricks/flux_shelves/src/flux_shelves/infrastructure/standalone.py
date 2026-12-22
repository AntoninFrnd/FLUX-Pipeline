"""The ports of the brick's own command line: one prefs file, no live Houdini, no other DCC driver.

Alone, the brick writes the Maya and Houdini shelf files and copies staged HDAs; a live HDA build, the ZBrush and
Unreal installs and the Maya autostart need the FLUX backend.
"""

from __future__ import annotations

from pathlib import Path

from flux_shelves.core.ports import HoudiniReply

NEEDS_BACKEND = "needs the FLUX backend"


class NoHoudini:
    """No live Houdini: every install takes the closed-Houdini path."""

    def is_connected(self) -> bool:
        """Never connected."""
        return False

    def run(self, code: str, timeout: float) -> HoudiniReply:
        """Refused: no session to run *code* in."""
        return {"ok": False, "error": NEEDS_BACKEND}

    def open_ports(self) -> list[int]:
        """No session."""
        return []

    def run_on(self, port: int, code: str, timeout: float) -> HoudiniReply:
        """Refused: no session to run *code* in."""
        return {"ok": False, "error": NEEDS_BACKEND}


def no_build(module: str, function: str, output: str) -> dict[str, object]:
    """A live HDA build is refused alone."""
    return {"ok": False, "error": NEEDS_BACKEND}


class NoBridges:
    """No Unreal, ZBrush or Maya autostart driver."""

    def unreal_editors(self) -> dict[str, str]:
        """No Unreal known."""
        return {}

    def unreal_project_engine(self) -> str | None:
        """Not installed."""
        return None

    def install_unreal(self, exe: str) -> tuple[bool, str]:
        """Refused alone."""
        return False, f"Unreal : {NEEDS_BACKEND}"

    def remove_unreal(self) -> tuple[bool, str]:
        """Refused alone."""
        return False, f"Unreal : {NEEDS_BACKEND}"

    def zbrush_data_dirs(self) -> list[Path]:
        """No ZBrush known."""
        return []

    def install_zbrush_bridge(self) -> tuple[bool, str]:
        """Refused alone."""
        return False, NEEDS_BACKEND

    def refresh_maya_autostart(self) -> dict[str, object] | None:
        """Nothing to refresh alone."""
        return None
