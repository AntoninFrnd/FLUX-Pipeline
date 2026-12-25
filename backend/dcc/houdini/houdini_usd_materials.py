"""Make the look that Houdini exports hold its materials whole.

A look is made on the asset, which already holds the look published before. Houdini then writes a material of the same
name as a change of that one, and a material used as it is not at all: alone, the file has nothing to render with.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false, reportUnknownParameterType=false
# pyright: reportAttributeAccessIssue=false

from __future__ import annotations

from pxr import Sdf, Usd, UsdShade


def complete_materials(file: str, stage: Usd.Stage) -> None:
    """Write in *file* the materials of *stage* that it uses or changes without defining them."""
    layer = Sdf.Layer.FindOrOpen(file)
    paths = _incomplete_materials(layer, stage)
    if not paths:
        return

    mask = Usd.StagePopulationMask(sorted(paths))
    whole = Usd.Stage.OpenMasked(stage.GetRootLayer(), stage.GetSessionLayer(), mask).Flatten()
    for path in sorted(paths):
        _define_folders(layer, stage, path)
        Sdf.CopySpec(whole, path, layer, path)
    layer.Save()


def _define_folders(layer: Sdf.Layer, stage: Usd.Stage, material: Sdf.Path) -> None:
    """The folders of the materials belong to the look too: only the root of the asset is defined elsewhere."""
    for path in material.GetParentPath().GetPrefixes():
        spec = Sdf.CreatePrimInLayer(layer, path)
        if not path.IsRootPrimPath():
            spec.specifier = Sdf.SpecifierDef
            spec.typeName = stage.GetPrimAtPath(path).GetTypeName()


def _incomplete_materials(layer: Sdf.Layer, stage: Usd.Stage) -> set[Sdf.Path]:
    candidates: set[Sdf.Path] = set()

    def collect(path: Sdf.Path) -> None:
        # The stage only shows the picked variant: what is written inside a variant stays as it is.
        if path.ContainsPrimVariantSelection():
            return
        if path.IsPrimPath():
            candidates.add(path)
        elif path.IsPrimPropertyPath() and path.name.startswith("material:binding"):
            relationship = layer.GetRelationshipAtPath(path)
            if relationship is not None:
                candidates.update(relationship.targetPathList.GetAddedOrExplicitItems())

    layer.Traverse(Sdf.Path.absoluteRootPath, collect)

    incomplete: set[Sdf.Path] = set()
    for path in candidates:
        spec = layer.GetPrimAtPath(path)
        is_whole = spec is not None and spec.specifier == Sdf.SpecifierDef
        if not is_whole and UsdShade.Material(stage.GetPrimAtPath(path)):
            incomplete.add(path)
    return incomplete
