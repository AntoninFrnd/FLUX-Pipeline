"""MayaShelf: the single FLUX shelf of Maya, built from the ticked tools, its icons, and its traces at uninstall.

The shelf goes to the user prefs of a Maya version and, when writable, to the Maya installation too. The tool
selection is kept in the machine prefs, so an uninstall then reinstall keeps the same choices.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_shelves.core.maya_tools import (
    KNOWN_KEY,
    MAYA_TOOLS,
    PIPELINE_FILE,
    SELECTION_KEY,
    SHELF_FILE,
    SHELF_PATTERN,
    compose_shelf,
    find_tool,
    known_tool_ids,
    selection_from_prefs,
    shelf_body,
)
from flux_shelves.core.ports import Prefs
from flux_shelves.infrastructure.user_dirs import UserDirs

log = get_logger(__name__)


@dataclass(frozen=True)
class MayaShelf:
    """Build, install and remove the FLUX shelf of Maya."""

    prefs: Prefs
    dirs: UserDirs
    # resources/shelves/maya: the tool .mel files and the icons/ folder.
    sources: Path

    def tools(self) -> list[dict[str, str]]:
        """The tool catalogue, as the Shelf Manager page lists it."""
        return [tool.as_row() for tool in MAYA_TOOLS]

    def selection(self) -> list[str]:
        """The ticked tool ids (every tool when nothing was saved)."""
        return selection_from_prefs(self.prefs.get(SELECTION_KEY), self.prefs.get(KNOWN_KEY))

    def save_selection(self, ids: Sequence[str]) -> None:
        """Keep the ticked *ids* and the catalogue they were picked from."""
        self.prefs.set(SELECTION_KEY, known_tool_ids(ids))
        self.prefs.set(KNOWN_KEY, [tool.id for tool in MAYA_TOOLS])

    def build_mel(self, ids: Sequence[str]) -> str:
        """shelf_Flux.mel with the buttons of the tools *ids*, then the pipeline buttons."""
        sections: list[tuple[str, str]] = []
        for tool_id in ids:
            tool = find_tool(tool_id)
            if tool is None:
                continue
            sections.append((tool.label, self._button_block(tool.filename)))

        sections.append(("FLUX", self._button_block(PIPELINE_FILE, warn=False)))
        return compose_shelf(sections)

    def is_installed(self, version: str) -> bool:
        """True when shelf_Flux.mel is in the prefs of Maya *version*."""
        return (self.dirs.maya_shelf_dir(version) / SHELF_FILE).is_file()

    def install(self, version: str, ids: Sequence[str] | None = None) -> tuple[bool, str]:
        """Write the shelf of the tools *ids* (or the saved selection) for Maya *version*, and save that selection."""
        chosen = list(ids) if ids is not None else self.selection()
        self.save_selection(chosen)

        shelf_dir = self.dirs.maya_shelf_dir(version)
        mel = self.build_mel(chosen)
        try:
            shelf_dir.mkdir(parents=True, exist_ok=True)
            (shelf_dir / SHELF_FILE).write_text(mel, encoding="utf-8")
        except OSError as exc:
            return False, f"Erreur : {exc}"

        self._deploy_icons(shelf_dir)
        self._write_install_copy(version, mel)

        count = len(known_tool_ids(chosen))
        return True, f"Shelf Flux installé ({count} tool(s)) → {shelf_dir / SHELF_FILE}"

    def remove(self, version: str) -> tuple[bool, str]:
        """Delete shelf_Flux.mel from the prefs of Maya *version* and from its installation."""
        target = self.dirs.maya_shelf_dir(version) / SHELF_FILE
        if not target.is_file():
            return False, f"Shelf not installed: {target}"
        try:
            target.unlink()
            log.info("Shelf removed: %s", target)
        except OSError as exc:
            log.error("Shelf removal failed: %s", exc)
            return False, f"Error: {exc}"

        install_dir = self.dirs.maya_install_shelf_dir(version)
        if install_dir is not None and (install_dir / SHELF_FILE).is_file():
            try:
                (install_dir / SHELF_FILE).unlink()
                log.info("Shelf removed from Maya dir: %s", install_dir)
            except OSError as exc:
                log.warning("Could not remove shelf from Maya dir (non-fatal): %s", exc)
        return True, f"Removed: {target}"

    def refresh(self, version: str) -> dict[str, object] | None:
        """Rewrite an installed shelf whose content drifted from the current catalogue; the report row, else None."""
        if not self.is_installed(version):
            return None

        wanted = self.build_mel(self.selection())
        try:
            current = (self.dirs.maya_shelf_dir(version) / SHELF_FILE).read_text(encoding="utf-8")
        except OSError:
            current = ""
        if current == wanted:
            return None

        ok, message = self.install(version)
        log.info("Auto-update Maya %s shelf: %s", version, message)
        return {"version": version, "ok": ok, "msg": message}

    def find_traces(self, version: str) -> list[Path]:
        """The FLUX shelves (current and older names) and shelf icons in the prefs of Maya *version*."""
        shelf_dir = self.dirs.maya_shelf_dir(version)
        # Path.glob never raises: a missing folder yields nothing.
        found = sorted(shelf_dir.glob(SHELF_PATTERN))

        icons_dir = shelf_dir.parent / "icons"
        for icon in self._icons():
            if (icons_dir / icon.name).is_file():
                found.append(icons_dir / icon.name)
        return found

    def remove_traces(self, version: str) -> list[str]:
        """Delete the FLUX shelves and icons of Maya *version* (FLUX uninstaller); the artist's own shelves stay."""
        targets = self.find_traces(version)
        install_dir = self.dirs.maya_install_shelf_dir(version)
        if install_dir is not None:
            targets += sorted(install_dir.glob(SHELF_PATTERN))

        removed: list[str] = []
        for target in targets:
            try:
                target.unlink()
                removed.append(str(target))
            except OSError as exc:
                log.warning("Uninstall: could not delete %s: %s", target, exc)
        return removed

    def _button_block(self, filename: str, *, warn: bool = True) -> str:
        source = self.sources / filename
        if not source.is_file():
            if warn:
                log.warning("Shelf tool source missing: %s", source)
            return ""
        return shelf_body(source.read_text(encoding="utf-8"))

    def _icons(self) -> list[Path]:
        icons_dir = self.sources / "icons"
        if not icons_dir.is_dir():
            return []
        return sorted(icons_dir.glob("*.png"))

    def _deploy_icons(self, shelf_dir: Path) -> None:
        # Maya finds a button's -image1 by file name on XBMLANGPATH, which holds <version>/prefs/icons.
        icons_dir = shelf_dir.parent / "icons"
        try:
            icons = self._icons()
            if icons:
                icons_dir.mkdir(parents=True, exist_ok=True)
            for icon in icons:
                shutil.copy2(icon, icons_dir / icon.name)
        except OSError as exc:
            log.warning("Could not deploy Maya shelf icons (non-fatal): %s", exc)

    def _write_install_copy(self, version: str, mel: str) -> None:
        install_dir = self.dirs.maya_install_shelf_dir(version)
        if install_dir is None:
            return
        try:
            (install_dir / SHELF_FILE).write_text(mel, encoding="utf-8")
        except OSError as exc:
            log.debug("Maya install dir not writable (non-fatal): %s", exc)
