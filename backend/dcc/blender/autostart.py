"""Installs the FLUX bridge in the startup folder of every Blender of this artist.

Blender runs each script of `scripts/startup` when it opens, no add-on to enable. A version only has a user folder
once it has been opened; the installed versions found on the machine get theirs too.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

from flux_runtime.logs import get_logger

log = get_logger(__name__)

_BRIDGE = Path(__file__).resolve().parent / "blender_bridge.py"
_INSTALLED_NAME = "flux_blender_bridge.py"
_VERSION = re.compile(r"\d+\.\d+")


def install(exe_path: str | None = None) -> dict[str, Any]:
    """Copy the bridge for every version, {"success", "message", "path"}."""
    folders = _startup_folders(exe_path)
    if not folders:
        return {"success": False, "message": "Blender introuvable : ouvre-le une fois, puis recommence", "path": None}
    written: list[str] = []
    for folder in folders:
        target = folder / _INSTALLED_NAME
        try:
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(_BRIDGE, target)
        except OSError as exc:
            return {"success": False, "message": f"{target} : {exc}", "path": None}
        written.append(str(target))
    log.info("Blender bridge installed: %s", ", ".join(written))
    return {"success": True, "message": "installed -> " + ", ".join(written), "path": written[0]}


def uninstall(exe_path: str | None = None) -> dict[str, Any]:
    """Remove the bridge from every version."""
    for folder in _startup_folders(exe_path):
        try:
            (folder / _INSTALLED_NAME).unlink(missing_ok=True)
        except OSError as exc:
            return {"success": False, "message": str(exc)}
    return {"success": True, "message": "uninstalled"}


def is_installed(exe_path: str | None = None) -> bool:
    """True when every Blender of the machine has the bridge."""
    folders = _startup_folders(exe_path)
    return bool(folders) and all((folder / _INSTALLED_NAME).is_file() for folder in folders)


def get_startup_file(exe_path: str | None = None) -> Path | None:
    """Where the bridge is, or would be, for the newest Blender."""
    folders = _startup_folders(exe_path)
    return folders[0] / _INSTALLED_NAME if folders else None


def diagnose() -> str:
    """Why Blender may not answer, in words."""
    if not is_installed():
        return "Bridge non installe : bouton Plug de Blender dans la barre de gauche"
    return "Bridge installe : relance Blender s'il etait deja ouvert"


def _startup_folders(exe_path: str | None) -> list[Path]:
    """The startup folder of each version, newest first."""
    scripts = os.environ.get("BLENDER_USER_SCRIPTS")
    if scripts:
        return [Path(scripts) / "startup"]
    root = Path(os.environ.get("APPDATA", Path.home())) / "Blender Foundation" / "Blender"
    versions = _user_versions(root) | _installed_versions(exe_path)
    newest_first = sorted(versions, key=_version_key, reverse=True)
    return [root / version / "scripts" / "startup" for version in newest_first]


def _user_versions(root: Path) -> set[str]:
    if not root.is_dir():
        return set()
    names = {folder.name for folder in root.iterdir()}
    return {name for name in names if _VERSION.fullmatch(name)}


def _installed_versions(exe_path: str | None) -> set[str]:
    """Versions of the Blender next to *exe_path* and in Program Files: each ships a folder named after its version."""
    homes = list((Path(os.environ.get("PROGRAMFILES", "")) / "Blender Foundation").glob("Blender*"))
    if exe_path:
        homes.append(Path(exe_path).parent)
    found: set[str] = set()
    for home in homes:
        found |= _user_versions(home)
    return found


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))
