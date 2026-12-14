"""Read the machine for DCC installs: glob patterns, the Windows registry, the Epic Games Launcher list.

Every function returns paths as declared; whether the file exists is checked by the caller once.
Off Windows the registry reads return nothing.
"""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path
from typing import cast

try:  # pragma: no cover - platform dependent
    import winreg
except ImportError:  # pragma: no cover
    winreg = None

_MAYA_KEY = r"SOFTWARE\Autodesk\Maya"
_PHOTOSHOP_KEY = r"SOFTWARE\Adobe\Photoshop"
_PHOTOSHOP_APP_PATH = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Photoshop.exe"
_EPIC_INSTALLS = Path("Epic") / "UnrealEngineLauncher" / "LauncherInstalled.dat"


def glob_files(pattern: str) -> list[str]:
    """Paths matching the glob *pattern*."""
    return glob.glob(pattern)


def is_file(path: str) -> bool:
    """True when *path* is an existing file."""
    return os.path.isfile(path)


def registry_candidates(launcher_key: str) -> list[str]:
    """Exe paths the registry (or the Epic launcher list) declares for *launcher_key*."""
    if launcher_key == "maya":
        return _maya_from_registry()
    if launcher_key == "photoshop":
        return _photoshop_from_registry()
    if launcher_key == "unreal":
        return epic_launcher_candidates(Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")))
    return []


def epic_launcher_candidates(program_data: Path) -> list[str]:
    """UnrealEditor.exe of every engine the Epic Games Launcher installed, on any drive.

    LauncherInstalled.dat is JSON: {"InstallationList": [{"InstallLocation": "D:\\Epic\\UE_5.6",
    "AppName": "UE_5.6"}, ...]}; entries that are not an engine (games) are skipped.
    """
    try:
        document: object = json.loads((program_data / _EPIC_INSTALLS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []

    installs = cast(dict[str, object], document).get("InstallationList") if isinstance(document, dict) else None
    if not isinstance(installs, list):
        return []

    editors: list[str] = []
    for install in cast(list[object], installs):
        if not isinstance(install, dict):
            continue
        entry = cast(dict[str, object], install)
        name = str(entry.get("AppName", ""))
        location = str(entry.get("InstallLocation") or "")
        if name.upper().startswith("UE_") and location:
            editors.append(os.path.join(location, "Engine", "Binaries", "Win64", "UnrealEditor.exe"))
    return editors


def _maya_from_registry() -> list[str]:
    # HKLM\SOFTWARE\Autodesk\Maya\2025\Setup\InstallPath  MAYA_INSTALL_LOCATION
    exes: list[str] = []
    for version in _subkeys(_MAYA_KEY):
        location = _value(rf"{_MAYA_KEY}\{version}\Setup\InstallPath", "MAYA_INSTALL_LOCATION")
        if location:
            exes.append(os.path.join(location, "bin", "maya.exe"))
    return exes


def _photoshop_from_registry() -> list[str]:
    # HKLM\SOFTWARE\Adobe\Photoshop\<version>  ApplicationPath, then App Paths (the exe itself).
    exes: list[str] = []
    for version in _subkeys(_PHOTOSHOP_KEY):
        folder = _value(rf"{_PHOTOSHOP_KEY}\{version}", "ApplicationPath")
        if folder:
            exes.append(os.path.join(folder, "Photoshop.exe"))

    app_path = _value(_PHOTOSHOP_APP_PATH)
    if app_path:
        exes.append(app_path.strip('"'))
    return exes


def _subkeys(key_path: str) -> list[str]:
    """Names of the subkeys of HKLM\\<key_path> (64-bit view), [] when absent."""
    if winreg is None:
        return []

    names: list[str] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            index = 0
            while True:
                try:
                    names.append(winreg.EnumKey(key, index))
                except OSError:
                    return names
                index += 1
    except OSError:
        return names


def _value(key_path: str, name: str = "") -> str | None:
    """A string value of HKLM\\<key_path> ("" = default value), None when absent."""
    if winreg is None:
        return None

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            value, _kind = winreg.QueryValueEx(key, name)
    except OSError:
        return None
    return str(value) if value else None
