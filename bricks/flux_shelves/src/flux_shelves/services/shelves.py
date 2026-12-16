"""Shelves: one entry for every DCC the Shelf Manager lists (Maya, Houdini, ZBrush, Unreal).

Maya gets the single FLUX shelf, Houdini its shelf file and the HDAs, ZBrush the FLUX interface and bridge, Unreal the
FLUX host project and its plugin (installed by the pipe's Unreal driver, a Bridges port).
"""

from __future__ import annotations

from dataclasses import dataclass

from flux_runtime.logs import get_logger

from flux_shelves.core.ports import Bridges
from flux_shelves.infrastructure.user_dirs import UserDirs
from flux_shelves.services.houdini_shelf import HoudiniShelf
from flux_shelves.services.maya_shelf import MayaShelf
from flux_shelves.services.zbrush_ui import ZBrushUi

SUPPORTED_DCCS = ("Maya", "Houdini", "ZBrush", "Unreal")

log = get_logger(__name__)


@dataclass(frozen=True)
class Shelves:
    """Versions, status, install and removal of the FLUX shelf of each DCC."""

    dirs: UserDirs
    maya: MayaShelf
    houdini: HoudiniShelf
    zbrush: ZBrushUi
    bridges: Bridges

    def versions(self, dcc: str) -> list[str]:
        """The versions of *dcc* found on this machine, sorted."""
        if dcc == "Maya":
            return self.dirs.maya_versions()
        if dcc == "Houdini":
            return self.dirs.houdini_versions()
        if dcc == "ZBrush":
            return self.zbrush.versions()
        if dcc == "Unreal":
            return sorted(self.bridges.unreal_editors(), key=_version_key)
        return []

    def is_installed(self, dcc: str, version: str) -> bool:
        """True when the FLUX shelf of *dcc* *version* is installed."""
        if dcc == "Maya":
            return self.maya.is_installed(version)
        if dcc == "Houdini":
            return self.houdini.is_installed(version)
        if dcc == "ZBrush":
            return self.zbrush.is_installed(version)
        if dcc == "Unreal":
            return self.bridges.unreal_project_engine() == version
        return False

    def install(self, dcc: str, version: str) -> tuple[bool, str]:
        """Install the FLUX shelf of *dcc* *version*. Returns (success, message)."""
        if dcc == "Maya":
            return self.maya.install(version)
        if dcc == "Houdini":
            return self.houdini.install(version)
        if dcc == "ZBrush":
            return self.zbrush.install(version)
        if dcc == "Unreal":
            exe = self.bridges.unreal_editors().get(version)
            if exe is None:
                return False, f"Unreal {version} introuvable."
            return self.bridges.install_unreal(exe)
        return False, f"DCC '{dcc}' is not supported."

    def remove(self, dcc: str, version: str) -> tuple[bool, str]:
        """Remove the FLUX shelf of *dcc* *version* (Houdini keeps its HDAs). Returns (success, message)."""
        if dcc == "Maya":
            return self.maya.remove(version)
        if dcc == "Houdini":
            return self.houdini.remove(version)
        if dcc == "ZBrush":
            return self.zbrush.remove(version)
        if dcc == "Unreal":
            return self.bridges.remove_unreal()
        return False, f"Cannot resolve shelf directory for {dcc} {version}."

    def reconcile(self) -> dict[str, list[dict[str, object]]]:
        """Refresh what FLUX already installed when the shipped content is newer; never install anywhere new.

        Maya: a shelf that drifted from the current catalogue is rewritten, and a stale autostart block refreshed.
        Houdini: nothing, the HDAs are only built live (copying staged files put old builds back, 2026-09-25).
        Best effort: a failure never blocks the backend start. Returns {"maya": [...], "houdini": [...]}.
        """
        report: dict[str, list[dict[str, object]]] = {"maya": [], "houdini": []}
        for version in self.dirs.maya_versions():
            row = self.maya.refresh(version)
            if row is not None:
                report["maya"].append(row)

        try:
            autostart = self.bridges.refresh_maya_autostart()
        except Exception as exc:  # noqa: BLE001  never block the start
            log.warning("Auto-update Maya autostart failed (non-fatal): %s", exc)
            autostart = None
        if autostart is not None and autostart.get("message") not in (None, "already_installed"):
            log.info("Auto-update Maya autostart: %s", autostart.get("message"))
            report["maya"].append({"autostart": autostart})
        return report


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split(".") if part.isdigit())
