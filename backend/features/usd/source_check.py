"""Is a USD file safe to publish alone? A publish copies one file: what it reads beside itself would be lost.

What it reads outside the project is copied with it (`outside_files`), so only the files of the project count here.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

import os
from pathlib import Path

from flux_runtime.logs import get_logger

from features.usd.outside_files import find_project, is_outside

log = get_logger(__name__)

_LAYER_EXTENSIONS = (".usd", ".usda", ".usdc")
_UDIM_TOKEN = "<UDIM>"
_NAMES_SHOWN = 3


def usd_source_problem(source: Path, version_folder: Path) -> str:
    """Why *source* cannot be copied alone into *version_folder*, empty when it can (or is not a USD layer)."""
    if source.suffix.lower() not in _LAYER_EXTENSIONS:
        return ""
    try:
        from pxr import Sdf, Tf, UsdUtils  # noqa: PLC0415 - a machine without pxr still publishes
    except ImportError:
        log.warning("pxr unavailable, USD source not checked: %s", source)
        return ""

    # An anonymous copy: the layer cache of the process never answers with an older version of the file.
    try:
        layer = Sdf.Layer.OpenAsAnonymous(str(source))
    except Tf.ErrorException as exc:
        log.warning("Unreadable USD %s: %s", source, exc)
        layer = None
    if layer is None:
        return f"{source.name} n'est pas un USD lisible : exporte-le à nouveau."

    sublayers, references, payloads = UsdUtils.ExtractExternalReferences(str(source))
    paths: list[str] = [*sublayers, *references, *payloads]
    project = find_project(version_folder)
    lost: list[str] = []
    for path in paths:
        is_embedded = project is not None and is_outside(project, _resolve(source.parent, path))
        if not is_embedded and _is_left_behind(path, source.parent, version_folder):
            lost.append(path)
    if not lost:
        return ""

    names = ", ".join(lost[:_NAMES_SHOWN])
    if len(lost) > _NAMES_SHOWN:
        names += "..."
    return (
        f"{source.name} lit d'autres fichiers à côté de lui ({names}) : ils ne seraient pas publiés. "
        "Exporte un USD en un seul fichier (flatten), ou publie depuis le logiciel."
    )


def _is_left_behind(path: str, source_folder: Path, version_folder: Path) -> bool:
    """True when the relative *path* exists from the source and no longer from the published version."""
    if Path(path).is_absolute():
        return False
    # Textures above the source folder keep their current behaviour: the DCC exports write them that way.
    is_layer = Path(path).suffix.lower() in (*_LAYER_EXTENSIONS, ".usdz")
    if not is_layer and path.replace("\\", "/").startswith("../"):
        return False
    return _exists(source_folder, path) and not _exists(version_folder, path)


def _resolve(folder: Path, path: str) -> Path:
    # normpath: Windows refuses "missing_folder/../file" although the file is there.
    return Path(os.path.normpath(folder / path))


def _exists(folder: Path, path: str) -> bool:
    target = _resolve(folder, path)
    if _UDIM_TOKEN in target.name:
        return any(target.parent.glob(target.name.replace(_UDIM_TOKEN, "[0-9]" * 4)))
    return target.exists()
