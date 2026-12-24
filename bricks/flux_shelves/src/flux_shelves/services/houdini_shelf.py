"""HoudiniShelf: the FLUX shelf file of Houdini, installed with the FLUX HDAs and reloaded in the open sessions.

The HDAs come with the shelf but never fail it: an HDA failure is only reported in the message. Removing the shelf
keeps the HDAs, the Houdini autostart still uses them (its own uninstall removes them).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from flux_runtime.logs import get_logger

from flux_shelves.core.hda_builds import HOUDINI_SHELF_FILE, reload_shelf_code
from flux_shelves.core.ports import Houdini
from flux_shelves.infrastructure.user_dirs import UserDirs

log = get_logger(__name__)

# Where the shelf file names the FLUX backend, which its buttons import.
_BACKEND_MARK = "__BACKEND__"


class HdaInstaller(Protocol):
    """What the shelf needs of the HDAs: install them for one version."""

    def install(self, version: str) -> tuple[bool, str]:
        """Install the FLUX HDAs of Houdini *version*."""
        ...


@dataclass(frozen=True)
class HoudiniShelf:
    """Install, check and remove the FLUX shelf of Houdini."""

    houdini: Houdini
    hdas: HdaInstaller
    dirs: UserDirs
    # resources/shelves/houdini/Flux.shelf
    source: Path

    def is_installed(self, version: str) -> bool:
        """True when Flux.shelf is in the toolbar folder of Houdini *version*."""
        return (self.dirs.houdini_toolbar_dir(version) / HOUDINI_SHELF_FILE).is_file()

    def install(self, version: str) -> tuple[bool, str]:
        """Copy Flux.shelf for Houdini *version*, install the HDAs (non-fatal) and reload the open sessions."""
        if not self.source.is_file():
            return False, f"Source shelf not found: {self.source}"

        destination = self.dirs.houdini_toolbar_dir(version) / HOUDINI_SHELF_FILE
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            # The source is <backend>/resources/shelves/houdini/Flux.shelf.
            backend = self.source.parents[3].as_posix()
            shelf = self.source.read_text(encoding="utf-8").replace(_BACKEND_MARK, backend)
            destination.write_text(shelf, encoding="utf-8")
            log.info("Shelf installed: %s → %s", self.source.name, destination)
        except OSError as exc:
            log.error("Shelf install failed: %s", exc)
            return False, f"Error: {exc}"

        message = f"Installed → {destination}"
        try:
            hda_ok, hda_message = self.hdas.install(version)
        except Exception as exc:  # noqa: BLE001  an HDA failure never fails the shelf install
            hda_ok, hda_message = False, f"Error: {exc}"
        if hda_ok:
            message += f" | HDA : {hda_message}"
        else:
            log.warning("HDA install failed (non-fatal): %s", hda_message)
            message += f" | HDA non installes : {hda_message}"

        reloaded = self.reload_in_sessions(destination)
        if reloaded:
            message += " | shelf rechargee dans Houdini " + ", ".join(f":{port}" for port in reloaded)
        return True, message

    def remove(self, version: str) -> tuple[bool, str]:
        """Delete Flux.shelf from Houdini *version*; the HDAs stay."""
        target = self.dirs.houdini_toolbar_dir(version) / HOUDINI_SHELF_FILE
        if not target.is_file():
            return False, f"Shelf not installed: {target}"
        try:
            target.unlink()
            log.info("Shelf removed: %s", target)
        except OSError as exc:
            log.error("Shelf removal failed: %s", exc)
            return False, f"Error: {exc}"
        return True, f"Removed: {target}"

    def reload_in_sessions(self, shelf_file: Path) -> list[int]:
        """Reload *shelf_file* in the open Houdini sessions reading that prefs folder; returns their ports."""
        try:
            ports = self.houdini.open_ports()
        except Exception as exc:  # noqa: BLE001  best effort, the file is installed anyway
            log.debug("Houdini scan for shelf reload failed: %s", exc)
            return []

        code = reload_shelf_code(str(shelf_file))
        reloaded: list[int] = []
        for port in ports:
            try:
                reply = self.houdini.run_on(port, code, timeout=20.0)
            except Exception as exc:  # noqa: BLE001  one session failing never stops the others
                reply = {"ok": False, "error": str(exc)}
            if reply.get("ok") and reply.get("result"):
                reloaded.append(port)
            elif not reply.get("ok"):
                log.warning("Shelf reload in Houdini :%s failed: %s", port, reply.get("error"))
        return reloaded
