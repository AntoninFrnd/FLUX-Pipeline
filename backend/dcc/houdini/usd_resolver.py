"""Give Houdini the USD resolver of FLUX, which opens the versions that a scene is frozen on.

A copy goes in the user's Houdini preferences with its own package file, so Houdini finds it without FLUX running.
Only the Houdini versions it was compiled for get it: on the others the scenes read `live/`.
"""

from __future__ import annotations

import contextlib
import json
import shutil
from pathlib import Path

from flux_runtime.logs import get_logger

log = get_logger(__name__)

COMPILED_RESOLVERS = Path(__file__).resolve().parents[2] / "resources" / "usd_resolver"
"""One folder per preferences folder: `houdini22.0`."""

_FOLDER = "flux_usd_resolver"
_PACKAGE = "flux_usd_resolver.json"


def install_resolver(prefs_dir: Path) -> bool:
    """False when no resolver was compiled for this Houdini, or when it cannot be written."""
    compiled = COMPILED_RESOLVERS / prefs_dir.name
    if not compiled.is_dir():
        return False
    try:
        for source in compiled.iterdir():
            _copy_when_changed(source, prefs_dir / _FOLDER / source.name)
        package = prefs_dir / "packages" / _PACKAGE
        package.parent.mkdir(parents=True, exist_ok=True)
        package.write_text(_package_text(prefs_dir / _FOLDER), encoding="utf-8")
    except OSError as exc:  # A running Houdini holds the file: the next install brings the new one.
        log.warning("USD resolver not installed in %s: %s", prefs_dir, exc)
        return False
    return True


def remove_resolver(prefs_dir: Path) -> None:
    for file in installed_files(prefs_dir):
        with contextlib.suppress(OSError):
            file.unlink()
    with contextlib.suppress(OSError):
        (prefs_dir / _FOLDER).rmdir()


def installed_files(prefs_dir: Path) -> list[Path]:
    files = [prefs_dir / "packages" / _PACKAGE]
    with contextlib.suppress(OSError):
        files.extend((prefs_dir / _FOLDER).iterdir())
    return [file for file in files if file.is_file()]


def _copy_when_changed(source: Path, target: Path) -> None:
    if target.is_file() and target.read_bytes() == source.read_bytes():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def _package_text(folder: Path) -> str:
    # The plugins that the user already declares stay: this one is added in front of them.
    plugins = {"PXR_PLUGINPATH_NAME": {"value": folder.as_posix(), "method": "prepend"}}
    return json.dumps({"env": [plugins]}, indent=2) + "\n"
