"""StaleFiles: old FLUX files left in the DCC prefs after a shelf reinstall (2026-10-10), listed with the reason.

Safety: only files FLUX ships are ever listed (Houdini flux_*.hda whose definitions are FLUX node types, Maya
shelf_Flux*.mel), never an artist's own HDA or shelf; remove deletes a path only when a fresh scan still lists it, so
the client cannot make the backend delete an arbitrary file.
Houdini: an HDA FLUX no longer ships (old name), a copy outside the otls folder the running Houdini reads (duplicate),
a backup of an older build. Maya: an older FLUX shelf name beside shelf_Flux.mel.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_shelves.core.hda_builds import forget_code, hda_filenames
from flux_shelves.core.maya_tools import SHELF_FILE, SHELF_PATTERN
from flux_shelves.core.ports import Houdini
from flux_shelves.infrastructure.hda_files import is_flux_hda, remove_if_empty, same_path
from flux_shelves.services.houdini_hdas import HoudiniHdas

log = get_logger(__name__)


@dataclass(frozen=True)
class StaleFiles:
    """List and delete the old FLUX files of one DCC version."""

    hdas: HoudiniHdas
    maya_shelf_dir: Path | None
    houdini: Houdini

    def scan(self, dcc: str, version: str) -> list[dict[str, str]]:
        """[{path, reason}] of the old FLUX files of *dcc* *version*; empty for a DCC without stale-file rules."""
        if dcc == "Houdini":
            return self._houdini(version, self.hdas.active_otls(version))
        if dcc == "Maya":
            return self._maya()
        return []

    def remove(self, dcc: str, version: str, paths: Sequence[str]) -> dict[str, list[str]]:
        """Delete the *paths* a fresh scan still lists. Returns {removed, skipped, failed}."""
        allowed: set[str] = set()
        for item in self.scan(dcc, version):
            allowed.add(same_path(Path(item["path"])))
        outcome: dict[str, list[str]] = {"removed": [], "skipped": [], "failed": []}
        for raw in paths:
            path = Path(raw)
            if same_path(path) not in allowed:
                outcome["skipped"].append(raw)
                continue
            try:
                path.unlink()
                outcome["removed"].append(raw)
                log.info("Old FLUX file removed: %s", path)
            except OSError as exc:
                outcome["failed"].append(f"{raw} : {exc}")

        if dcc == "Houdini" and outcome["removed"]:
            self._forget_in_houdini(outcome["removed"])
        for raw in outcome["removed"]:
            if Path(raw).parent.name == "backup":
                remove_if_empty(Path(raw).parent)
        return outcome

    def _houdini(self, version: str, active: Path | None) -> list[dict[str, str]]:
        current = hda_filenames()
        folders = list(self.hdas.otls_dirs(version))
        if active is not None and same_path(active) not in {same_path(folder) for folder in folders}:
            folders.insert(0, active)

        found: list[dict[str, str]] = []
        for otls in folders:
            for hda in _flux_hdas(otls):
                reason = _houdini_reason(hda, current, active)
                if reason:
                    found.append({"path": str(hda), "reason": reason})

        # The offline staging copy is FLUX's own folder: only old names are stale there.
        try:
            staged = sorted(self.hdas.staging.glob("flux_*.hda"))
        except OSError:
            staged = []
        for hda in staged:
            if hda.name not in current and is_flux_hda(hda):
                found.append({"path": str(hda), "reason": "copie FLUX hors ligne d'une HDA qui n'existe plus"})
        return found

    def _maya(self) -> list[dict[str, str]]:
        if self.maya_shelf_dir is None:
            return []
        try:
            shelves = sorted(self.maya_shelf_dir.glob(SHELF_PATTERN))
        except OSError:
            return []
        reason = f"ancien shelf FLUX (le shelf actuel est {SHELF_FILE})"
        stale: list[dict[str, str]] = []
        for shelf in shelves:
            if shelf.name != SHELF_FILE and shelf.is_file():
                stale.append({"path": str(shelf), "reason": reason})
        return stale

    def _forget_in_houdini(self, paths: Sequence[str]) -> None:
        try:
            self.houdini.run(forget_code(paths), timeout=20.0)
        except Exception as exc:  # noqa: BLE001  the files are gone anyway
            log.debug("Houdini uninstall of removed HDAs failed: %s", exc)


def _flux_hdas(otls: Path) -> list[Path]:
    try:
        candidates = sorted(otls.glob("flux_*.hda")) + sorted((otls / "backup").glob("flux_*.hda"))
    except OSError:
        return []
    return [hda for hda in candidates if is_flux_hda(hda)]


def _houdini_reason(hda: Path, current: set[str], active: Path | None) -> str:
    if hda.parent.name == "backup":
        return "sauvegarde d'une ancienne construction"
    if hda.name not in current:
        return "HDA FLUX qui n'existe plus (ancien nom)"
    if active is not None and same_path(hda.parent) != same_path(active):
        return f"copie en double : Houdini lit {active}"
    return ""
