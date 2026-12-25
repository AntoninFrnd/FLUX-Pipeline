"""Open and write USD files, their groups included, and follow the paths written in them.

A file is always read as an anonymous copy: the layer cache of USD would answer with an older content after a republish,
and editing a cached layer would change the scene open in the DCC.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

import os
import uuid
from pathlib import Path, PureWindowsPath

from pxr import Sdf, Tf, Usd, UsdUtils

from flux_usd.core.reports import ExternalFile, UsdFileError

_UDIM = "<UDIM>"


def open_copy(file: Path) -> Sdf.Layer:
    """An anonymous copy of the layer *file*, free to edit."""
    try:
        layer = Sdf.Layer.OpenAsAnonymous(str(file))
    except Tf.ErrorException as exc:
        raise UsdFileError(f"{file} is not a readable USD file: {exc}") from exc
    if layer is None:
        raise UsdFileError(f"{file} is not a readable USD file")
    return layer


def open_anchored(file: Path) -> Sdf.Layer:
    """A copy like `open_copy`, which still finds the files beside *file*."""
    layer = open_copy(file)

    # An anonymous layer has no folder: its relative paths must become absolute to be found.
    def absolute(path: str) -> str:
        target = _resolve(path, file.parent)
        return target.as_posix() if path and _exists(target) else path

    UsdUtils.ModifyAssetPaths(layer, absolute)
    return layer


def compose(file: Path) -> Usd.Stage:
    """The stage of *file*, with the files it reads."""
    return Usd.Stage.Open(open_anchored(file))


def open_merged(file: Path) -> Sdf.Layer:
    """An anonymous copy of *file* with its sublayers merged in: Houdini saves a stage in several files by default."""
    layer = open_copy(file)
    if not layer.subLayerPaths:
        return layer
    # Not a full flatten, which would keep only the selected variants.
    return UsdUtils.FlattenLayerStack(compose(file))


def external_files(layer: Sdf.Layer, folder: Path) -> list[ExternalFile]:
    """Every file that *layer* reads, its relative paths starting from *folder*."""
    paths: set[str] = set()

    def collect(path: str) -> str:
        paths.add(path)
        return path

    # The walk of USD itself sees sublayers, arcs, variants and time samples. It may edit, hence the copy.
    scratch = Sdf.Layer.CreateAnonymous()
    scratch.TransferContent(layer)
    UsdUtils.ModifyAssetPaths(scratch, collect)

    files: list[ExternalFile] = []
    for path in sorted(paths - {""}):
        resolved = _resolve(path, folder)
        files.append(ExternalFile(path, resolved.as_posix(), _is_absolute(path), _exists(resolved)))
    return files


def tiles_of(file: Path) -> list[Path]:
    """The files on disk that *file* names: one, or the tiles of a UDIM texture. Empty when there is none."""
    if _UDIM in file.name:
        return sorted(file.parent.glob(file.name.replace(_UDIM, "[0-9]" * 4)))
    return [file] if file.exists() else []


def define_group(layer: Sdf.Layer, path: Sdf.Path, kind: str = "group") -> None:
    """A prim that sorts others. Without a kind on every group, no asset below counts as a model."""
    prim = Sdf.CreatePrimInLayer(layer, path)
    prim.specifier = Sdf.SpecifierDef
    prim.typeName = "Xform"
    prim.kind = kind


def has_relative_path(file: Path, folder: Path) -> bool:
    """False when *file* is on another drive than *folder*."""
    try:
        os.path.relpath(file, folder)
    except ValueError:
        return False
    return True


def write_layer(layer: Sdf.Layer, source_folder: Path, destination: Path) -> None:
    """Write *layer*, read from *source_folder*, with paths relative to the folder of *destination*."""

    def relative(path: str) -> str:
        return _relative_path(path, source_folder, destination.parent)

    UsdUtils.ModifyAssetPaths(layer, relative)
    # Written beside, then put in place in one move: nobody reads a half-written file, a failure keeps the old one.
    temporary = destination.with_name(f"{destination.stem}.{uuid.uuid4().hex}{destination.suffix}")
    try:
        if not layer.Export(str(temporary)):
            raise UsdFileError(f"{destination} cannot be written")
        temporary.replace(destination)
    except (Tf.ErrorException, OSError) as exc:
        raise UsdFileError(f"{destination} cannot be written: {exc}") from exc
    finally:
        temporary.unlink(missing_ok=True)


def _relative_path(path: str, source_folder: Path, result_folder: Path) -> str:
    target = _resolve(path, source_folder)
    # A bare name that is not beside the file is found by the search path of USD: it does not depend on the folder.
    is_anchored = Path(path).is_absolute() or path.startswith(("./", "../")) or _exists(target)
    if not path or not is_anchored:
        return path

    if not has_relative_path(target, result_folder):
        return target.as_posix()
    relative = Path(os.path.relpath(target, result_folder)).as_posix()
    return relative if relative.startswith("../") else f"./{relative}"


def _resolve(path: str, folder: Path) -> Path:
    # normpath: Windows refuses "missing_folder/../file" although the file is there.
    return Path(os.path.normpath(folder / path))


def _is_absolute(path: str) -> bool:
    """True for an absolute path of any system: a file made on Windows can be checked on a Linux farm."""
    return path.startswith(("/", "\\")) or bool(PureWindowsPath(path).drive)


def _exists(file: Path) -> bool:
    return bool(tiles_of(file))
