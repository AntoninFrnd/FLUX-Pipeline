"""Freeze the versions that a USD file reads, without changing it: the pins file of the FLUX resolver.

The files keep their paths to `live/`. The compiled resolver (`bricks/flux_usd/resolver`) reads the pins file named by
FLUX_USD_PINS and opens the versions written there. Without the resolver the same files open, on `live/`.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import cast

from core.publish_store.usd_pointer import read_layer_flux
from flux_naming.constants import LIVE_LABEL
from flux_usd import UsdFileError
from pxr import Tf, UsdUtils


def write_pins(entry: Path, pins_file: Path) -> dict[str, str]:
    """Write the versions that *entry* reads now, all its variants included, and return them.

    Raises UsdFileError when *entry* cannot be read, or when one of its live files does not say its version.
    """
    pins: dict[str, str] = {}
    for live in _live_files(entry):
        version = _version_of(live)
        pins[_relative(live, pins_file.parent)] = _relative(version, pins_file.parent)

    temporary = pins_file.with_suffix(".tmp")
    temporary.write_text(json.dumps({"pins": pins}, indent=2) + "\n", encoding="utf-8")
    temporary.replace(pins_file)
    return pins


def missing_pins(pins_file: Path) -> list[str]:
    """The pinned versions that are no longer on disk. Raises UsdFileError when the pins file cannot be read."""
    try:
        document = json.loads(pins_file.read_text(encoding="utf-8"))
        pins = cast("dict[str, str]", document["pins"])
        versions = list(pins.values())
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise UsdFileError(f"{pins_file} is not a readable pins file: {exc}") from exc

    missing: list[str] = []
    for version in versions:
        if not (pins_file.parent / version).is_file():
            missing.append(version)
    return missing


def _live_files(entry: Path) -> list[Path]:
    try:
        layers, _assets, _missing = UsdUtils.ComputeAllDependencies(str(entry))
    except Tf.ErrorException as exc:
        raise UsdFileError(f"{entry} is not a readable USD file: {exc}") from exc
    if not layers:
        raise UsdFileError(f"{entry} is not a readable USD file")

    files: set[Path] = set()
    for layer in layers:
        file = Path(os.path.normpath(layer.realPath))
        if file.parent.name == LIVE_LABEL:
            files.add(file)
    return sorted(files)


def _version_of(live: Path) -> Path:
    target = (read_layer_flux(live) or {}).get("target")
    if not target:
        raise UsdFileError(f"{live} does not say which version it is")
    return Path(os.path.normpath(live.parent / target))


def _relative(file: Path, folder: Path) -> str:
    try:
        return Path(os.path.relpath(file, folder)).as_posix()
    except ValueError as exc:  # The resolver joins every path to the folder of the pins file.
        raise UsdFileError(f"{file} is on another drive than {folder}") from exc
