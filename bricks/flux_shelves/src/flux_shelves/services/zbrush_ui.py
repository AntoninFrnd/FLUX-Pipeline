"""ZBrushUi: the FLUX ZBrush "shelf", the FLUX interface file plus the FLUX bridge plugin.

ZBrush loads ZStartup/CustomUserInterface<YEAR>.cfg at launch, so installing writes that file. The artist's own one is
kept aside once as .before_flux and given back by remove. The FLUX buttons (Export FLUX, Save +1) are not in the .cfg:
the bridge, installed at the same time, adds them as a FLUX menu.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from flux_runtime.logs import get_logger

BACKUP_SUFFIX = ".before_flux"
DEFAULT_YEAR = "2026"
YEAR_PATTERN = re.compile(r"(20\d\d)")

log = get_logger(__name__)


def version_of(data_dir: Path) -> str:
    """'Maxon ZBrush 2026_F3C8B4C4' -> '2026'; a folder with no year keeps its name."""
    match = YEAR_PATTERN.search(data_dir.name)
    return match.group(1) if match else data_dir.name


def cfg_path(data_dir: Path, version: str) -> Path:
    """The CustomUserInterface cfg ZBrush reads in *data_dir* (an existing name first)."""
    zstartup = data_dir / "ZStartup"
    found = sorted(zstartup.glob("CustomUserInterface*.cfg"))
    if found:
        return found[-1]
    year = version if version.isdigit() else DEFAULT_YEAR
    return zstartup / f"CustomUserInterface{year}.cfg"


@dataclass(frozen=True)
class ZBrushUi:
    """Install, check and remove the FLUX interface of the ZBrush versions of one machine."""

    data_dirs: Callable[[], list[Path]]
    # resources/shelves/zbrush/flux_ui_zbrush.cfg
    source: Path
    install_bridge: Callable[[], tuple[bool, str]]

    def versions(self) -> list[str]:
        """The ZBrush versions of this machine."""
        found: list[str] = []
        for data_dir in self.data_dirs():
            version = version_of(data_dir)
            if version not in found:
                found.append(version)
        return sorted(found)

    def is_installed(self, version: str) -> bool:
        """True when ZBrush *version* reads the FLUX interface file."""
        data_dir = self._data_dir(version)
        if data_dir is None or not self.source.is_file():
            return False
        target = cfg_path(data_dir, version)
        try:
            return target.is_file() and target.read_bytes() == self.source.read_bytes()
        except OSError:
            return False

    def install(self, version: str) -> tuple[bool, str]:
        """Write the FLUX interface for ZBrush *version*, keep the artist's own once, then install the bridge."""
        data_dir = self._data_dir(version)
        if data_dir is None:
            return False, f"Dossier de donnees ZBrush {version} introuvable"
        if not self.source.is_file():
            return False, f"UI FLUX introuvable : {self.source}"

        target = cfg_path(data_dir, version)
        backup = target.with_name(target.name + BACKUP_SUFFIX)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            # The artist's own UI is kept once, never overwritten by a later reinstall.
            if target.is_file() and not backup.exists() and target.read_bytes() != self.source.read_bytes():
                shutil.copy2(target, backup)
            shutil.copyfile(self.source, target)
        except OSError as exc:
            return False, f"Erreur : {exc}"

        message = f"UI FLUX installee -> {target}"
        try:
            bridge_ok, bridge_message = self.install_bridge()
        except Exception as exc:  # noqa: BLE001  the UI is installed, the bridge is secondary
            bridge_ok, bridge_message = False, str(exc)
        if bridge_ok:
            message += " | bridge FLUX (menu FLUX : Export FLUX, Save +1) installe"
        else:
            message += f" | bridge non installe : {bridge_message}"
        log.info("%s", message)
        return True, message + " | relance ZBrush"

    def remove(self, version: str) -> tuple[bool, str]:
        """Give the artist's interface back to ZBrush *version*, or its default one when none was kept."""
        data_dir = self._data_dir(version)
        if data_dir is None:
            return False, f"Dossier de donnees ZBrush {version} introuvable"

        target = cfg_path(data_dir, version)
        backup = target.with_name(target.name + BACKUP_SUFFIX)
        try:
            if backup.is_file():
                shutil.move(str(backup), str(target))
                return True, f"UI d'origine restauree -> {target} | relance ZBrush"
            if self.is_installed(version):
                target.unlink()
                return True, f"UI FLUX retiree (ZBrush reprend son UI par defaut) -> {target}"
        except OSError as exc:
            return False, f"Erreur : {exc}"
        return False, "L'UI FLUX n'est pas installee"

    def _data_dir(self, version: str) -> Path | None:
        for data_dir in self.data_dirs():
            if version_of(data_dir) == version:
                return data_dir
        return None
