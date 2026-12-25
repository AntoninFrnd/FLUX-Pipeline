"""Do the caches of a shot go with the assets it casts? A cache only fits the mesh it was made on.

Each finding says in `where` the file of the element that must be published again.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping

from pxr import Sdf, Usd, UsdGeom, UsdSkel

from flux_usd.core.departments import LOD_SET
from flux_usd.core.reports import Finding, Level
from flux_usd.core.shot_plan import Element
from flux_usd.services.assembly.layers import open_masked


def check_cached_lods(entry: Sdf.Layer, shot: Usd.Stage, stages: Mapping[Element, Usd.Stage]) -> Iterator[Finding]:
    """The point caches that land on another LOD than theirs. *shot* is the stage of *entry*, without its payloads."""
    for element, stage in stages.items():
        cached = [prim.GetPath() for prim in stage.TraverseAll() if prim.HasAttribute("points")]
        asset = shot.GetPrimAtPath(element.prim)
        if not cached or not asset or not asset.GetVariantSets().HasVariantSet(LOD_SET):
            continue

        # Not GetVariantSelection: it answers nothing for a set that the file itself does not hold.
        choices = stage.GetPrimAtPath(element.prim).GetMetadata("variantSelection") or {}
        made_on = choices.get(LOD_SET)
        shown = asset.GetVariantSet(LOD_SET).GetVariantSelection()
        if made_on and made_on != shown:
            message = f"made on the LOD {made_on}, the shot shows {shown}: the points land on another mesh"
            yield Finding(Level.WARNING, "cacheLod", str(element.file), message)
        elif not made_on and _has_mesh(entry, cached):
            message = "the cache does not say the LOD it was made on: another one would take its points"
            yield Finding(Level.WARNING, "cacheLod", str(element.file), message)


def check_still_hair(
    entry: Sdf.Layer, animated: Iterable[Element], stages: Mapping[Element, Usd.Stage]
) -> Iterator[Finding]:
    """The hair that stays at rest while its character moves: no weights, and no cache in this shot."""
    cached: set[Sdf.Path] = set()
    for stage in stages.values():
        cached.update(prim.GetPath() for prim in stage.TraverseAll() if prim.HasAttribute("points"))

    for element in animated:
        loaded = open_masked(entry, [Sdf.Path(element.prim)])
        still: list[str] = []
        for prim in loaded.Traverse():
            if prim.IsA(UsdGeom.Curves) and prim.GetPath() not in cached and not _is_skinned(prim):
                still.append(prim.GetName())

        if still:
            message = f"{', '.join(still)} stays still while the character moves: publish the groom of this shot (cfx)"
            yield Finding(Level.WARNING, "stillHair", str(element.file), message)


def _is_skinned(prim: Usd.Prim) -> bool:
    weights = UsdGeom.PrimvarsAPI(prim).FindPrimvarWithInheritance(UsdSkel.Tokens.primvarsSkelJointWeights)
    return weights.HasAuthoredValue()


def _has_mesh(entry: Sdf.Layer, paths: list[Sdf.Path]) -> bool:
    """False for a groom cache, which fits every LOD: only the meshes have some."""
    loaded = open_masked(entry, paths)
    prims = map(loaded.GetPrimAtPath, paths)
    return any(prim.IsA(UsdGeom.Mesh) for prim in prims)
