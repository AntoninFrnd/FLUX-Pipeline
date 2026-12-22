"""Where Maya and Houdini read their user shelves and HDAs on this machine.

MAYA_APP_DIR and HOUDINI_USER_PREF_DIR win when set; otherwise the real Documents folder (OneDrive or school
redirects), and for Houdini the home folder too, since which one Houdini reads varies per machine.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PROGRAM_FILES = r"C:\Program Files"
DEFAULT_PROGRAM_FILES_X86 = r"C:\Program Files (x86)"


def documents_dir() -> Path:
    """The user's real Documents folder from the Windows registry, ~/Documents elsewhere."""
    try:
        import winreg  # noqa: PLC0415  Windows only

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
        )
        documents, _kind = winreg.QueryValueEx(key, "Personal")
        winreg.CloseKey(key)
        return Path(str(documents))
    except (ImportError, OSError):
        return Path.home() / "Documents"


def staging_dir(environment: Mapping[str, str]) -> Path:
    """%APPDATA%/FLUX/dcc/houdini: the copy of the last live-built HDAs, used while Houdini is closed."""
    appdata = environment.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "FLUX" / "dcc" / "houdini"


@dataclass(frozen=True)
class UserDirs:
    """The DCC user folders of one machine, read from its environment and its Documents and home folders."""

    environment: Mapping[str, str]
    documents: Path
    home: Path

    def maya_root(self) -> Path:
        """The folder holding one sub-folder per Maya version."""
        if "MAYA_APP_DIR" in self.environment:
            return Path(self.environment["MAYA_APP_DIR"])
        return self.documents / "maya"

    def maya_shelf_dir(self, version: str) -> Path:
        """prefs/shelves of Maya *version*."""
        return self.maya_root() / version / "prefs" / "shelves"

    def maya_install_shelf_dir(self, version: str) -> Path | None:
        """scripts/shelves of the Maya *version* installation, None when it is not found."""
        candidates: list[Path] = []
        if "MAYA_LOCATION" in self.environment:
            candidates.append(Path(self.environment["MAYA_LOCATION"]) / "scripts" / "shelves")

        for program_files in (
            self.environment.get("PROGRAMFILES", DEFAULT_PROGRAM_FILES),
            self.environment.get("PROGRAMFILES(X86)", DEFAULT_PROGRAM_FILES_X86),
        ):
            candidates.append(Path(program_files) / "Autodesk" / f"Maya{version}" / "scripts" / "shelves")

        for candidate in candidates:
            if candidate.is_dir():
                return candidate
        return None

    def maya_versions(self) -> list[str]:
        """The Maya versions with a user folder."""
        root = self.maya_root()
        if not root.is_dir():
            return []
        names: list[str] = []
        for folder in sorted(root.iterdir()):
            if folder.is_dir() and folder.name[:1].isdigit():
                names.append(folder.name)
        return names

    def houdini_toolbar_dir(self, version: str) -> Path:
        """The toolbar folder (shelf files) of Houdini *version*."""
        if "HOUDINI_USER_PREF_DIR" in self.environment:
            return Path(self.environment["HOUDINI_USER_PREF_DIR"]) / "toolbar"
        return self.documents / f"houdini{version}" / "toolbar"

    def houdini_versions(self) -> list[str]:
        """The Houdini versions with a houdiniX.Y folder in Documents."""
        if not self.documents.is_dir():
            return []
        versions: list[str] = []
        for folder in sorted(self.documents.iterdir()):
            if not folder.is_dir() or not folder.name.lower().startswith("houdini"):
                continue
            suffix = folder.name[len("houdini") :]
            if suffix[:1].isdigit():
                versions.append(suffix)
        return versions

    def houdini_otls_dirs(self, version: str) -> list[Path]:
        """Every otls folder Houdini *version* may read HDAs from.

        The prefs live under the home folder or the Documents folder depending on the machine; the HDAs go under
        every candidate whose houdiniX.Y exists, else flux_importer never registers ("Invalid node type name").
        """
        if "HOUDINI_USER_PREF_DIR" in self.environment:
            return [Path(self.environment["HOUDINI_USER_PREF_DIR"]) / "otls"]

        folders: list[Path] = []
        # Home first: the plain ~/houdiniX.Y is Houdini's default.
        for base in (self.home, self.documents):
            prefs = base / f"houdini{version}"
            otls = prefs / "otls"
            if prefs.is_dir() and otls not in folders:
                folders.append(otls)
        return folders


def machine_dirs() -> UserDirs:
    """The user folders of this machine as the process sees it."""
    return UserDirs(environment=os.environ, documents=documents_dir(), home=Path.home())
