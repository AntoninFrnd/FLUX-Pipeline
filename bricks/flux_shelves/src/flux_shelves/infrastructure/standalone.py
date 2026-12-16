"""The ports of the brick's own command line: one prefs file, no live Houdini, no other DCC driver.

Alone, the brick writes the Maya and Houdini shelf files and copies staged HDAs; a live HDA build, the ZBrush and
Unreal installs and the Maya autostart need the FLUX backend.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flux_runtime.json_files import read_json, write_json

from flux_shelves.core.ports import HoudiniReply

NEEDS_BACKEND = "needs the FLUX backend"


@dataclass(frozen=True)
class FilePrefs:
    """The prefs of this workstation in one JSON file."""

    path: Path

    def get(self, key: str) -> object:
        """The value under *key*, None when there is none."""
        stored = read_json(self.path)
        return stored.get(key) if isinstance(stored, dict) else None

    def set(self, key: str, value: object) -> None:
        """Store *value* under *key*; raises OSError when the file could not be written."""
        stored = read_json(self.path)
        prefs = stored if isinstance(stored, dict) else {}
        prefs[key] = value
        if not write_json(self.path, prefs):
            raise OSError(f"Ecriture de {self.path.name} impossible")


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
