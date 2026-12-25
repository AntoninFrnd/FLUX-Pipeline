"""Turn the native USD export of a DCC into the file a department publishes."""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from pathlib import Path

from pxr import Sdf

from flux_usd.core.departments import LOD_SET, Department, belongs
from flux_usd.core.reports import CleanReport
from flux_usd.infrastructure.usd_files import define_group, open_merged, write_layer
from flux_usd.services.format.content import remove_foreign_content
from flux_usd.services.format.root import gather_under_root, geometry_roots, isolate_element, root_path
from flux_usd.services.format.signing import sign_layer
from flux_usd.services.format.textures import deduce_color_spaces, share_known_color_spaces


def clean_file(
    source: Path, destination: Path, department: Department, prim: str, fps: float, lod: str = ""
) -> CleanReport:
    """Write in *destination* what *department* publishes from *source*, all of it under *prim*.

    *prim* is the name of the asset, `hero`, or for a file of a shot the path of its element, `/assets/char/hero01`.

    *lod* is the level of detail that a point cache was made on: the shot then shows that one, whatever its layout
    picks, or the points would land on another mesh. Empty: the one that the export picks, if any.

    *source* is never modified. *fps* is the project rate, written only when nothing is animated: an animated file
    keeps its own rate, and the check compares it. Raises UsdFileError when a file cannot be read or written, ValueError
    when *prim* is not a prim path or when both paths are the same file.
    """
    root = root_path(prim)
    if source.resolve() == destination.resolve():
        raise ValueError(f"the result would overwrite the export: {source}")

    layer = open_merged(source)
    surroundings = isolate_element(layer, root)
    # Before the cleaning, which removes the geometry of most departments.
    main_roots = geometry_roots(layer)
    removed = remove_foreign_content(layer, department)
    moved = gather_under_root(layer, root, main_roots)
    _finish_root(layer, root, department)
    if lod:
        layer.GetPrimAtPath(root).variantSelections[LOD_SET] = lod
    _finish_layer(layer, root, fps)
    deduce_color_spaces(layer)
    share_known_color_spaces(layer)
    if department.is_signed:
        sign_layer(layer)

    write_layer(layer, source.parent, destination)
    return CleanReport(str(destination), surroundings + removed, moved)


def _finish_root(layer: Sdf.Layer, path: Sdf.Path, department: Department) -> None:
    root = layer.GetPrimAtPath(path)
    root_type = department.root_types[0]
    if root.typeName not in department.root_types:
        # USD refuses an empty type: it is removed first, then written when there is one.
        root.ClearInfo("typeName")
        if root_type:
            root.typeName = root_type

    if department.kind:
        root.kind = department.kind
    else:
        root.ClearInfo("kind")

    # Without a transform, the position of the layout would be added to the animation. Maya writes none at the origin.
    if belongs("xformOpOrder", department.writes) and "xformOpOrder" not in root.properties:
        order = Sdf.AttributeSpec(root, "xformOpOrder", Sdf.ValueTypeNames.TokenArray, Sdf.VariabilityUniform)
        order.default = []

    # In a shot, a file that only writes on an asset must not make it exist: the casting does.
    groups = path.GetPrefixes()[:-1]
    exists = bool(root_type) or not groups
    root.specifier = Sdf.SpecifierDef if exists else Sdf.SpecifierOver
    for group in groups if exists else []:
        define_group(layer, group)


def _finish_layer(layer: Sdf.Layer, root: Sdf.Path, fps: float) -> None:
    layer.defaultPrim = root.GetPrefixes()[0].name
    # The render settings it names are never part of a department file.
    layer.pseudoRoot.ClearInfo("renderSettingsPrimPath")

    if not layer.ListAllTimeSamples():
        layer.ClearStartTimeCode()
        layer.ClearEndTimeCode()
        layer.timeCodesPerSecond = fps
        layer.framesPerSecond = fps
