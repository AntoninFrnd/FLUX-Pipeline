"""Turn the native USD export of a DCC into the file a department publishes."""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from pathlib import Path

from pxr import Sdf

from flux_usd.core.departments import Department
from flux_usd.core.reports import CleanReport
from flux_usd.infrastructure.usd_files import open_merged, write_layer
from flux_usd.services.format.content import remove_foreign_content
from flux_usd.services.format.root import gather_under_root, geometry_roots
from flux_usd.services.format.textures import share_known_color_spaces


def clean_file(source: Path, destination: Path, department: Department, name: str, fps: float) -> CleanReport:
    """Write in *destination* what *department* publishes from *source*, under one root prim `/name`.

    *source* is never modified. *fps* is the project rate, written only when nothing is animated: an animated file
    keeps its own rate, and the check compares it. Raises UsdFileError when a file cannot be read or written, ValueError
    when *name* is not a prim name or when both paths are the same file.
    """
    if not Sdf.Path.IsValidIdentifier(name):
        raise ValueError(f"not a valid prim name: {name!r}")
    if source.resolve() == destination.resolve():
        raise ValueError(f"the result would overwrite the export: {source}")

    layer = open_merged(source)
    # Before the cleaning, which removes the geometry of most departments.
    main_roots = geometry_roots(layer)
    removed = remove_foreign_content(layer, department)
    moved = gather_under_root(layer, name, main_roots)
    _finish_root(layer.GetPrimAtPath(f"/{name}"), department)
    _finish_layer(layer, name, fps)
    share_known_color_spaces(layer)

    write_layer(layer, source.parent, destination)
    return CleanReport(str(destination), removed, moved)


def _finish_root(root: Sdf.PrimSpec, department: Department) -> None:
    root.specifier = Sdf.SpecifierDef
    if root.typeName not in department.root_types:
        # USD refuses an empty type: it is removed first, then written when there is one.
        root.ClearInfo("typeName")
        root_type = department.root_types[0]
        if root_type:
            root.typeName = root_type

    if department.kind:
        root.kind = department.kind
    else:
        root.ClearInfo("kind")


def _finish_layer(layer: Sdf.Layer, name: str, fps: float) -> None:
    layer.defaultPrim = name
    # The render settings it names are never part of a department file.
    layer.pseudoRoot.ClearInfo("renderSettingsPrimPath")

    if not layer.ListAllTimeSamples():
        layer.ClearStartTimeCode()
        layer.ClearEndTimeCode()
        layer.timeCodesPerSecond = fps
        layer.framesPerSecond = fps
