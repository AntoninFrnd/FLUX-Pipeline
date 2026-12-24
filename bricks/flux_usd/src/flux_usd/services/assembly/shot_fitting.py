"""Do the animation and the caches of a shot go with the assets it casts? A cache only fits the mesh it was made on.

Each finding says in `where` the file of the element that must be published again.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Iterator, Mapping

from pxr import Sdf, Usd, UsdGeom, UsdSkel

from flux_usd.core.departments import LOD_SET
from flux_usd.core.reports import Finding, Level
from flux_usd.core.shot_plan import Element
from flux_usd.core.signature import lost_names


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


def check_joints(entry: Sdf.Layer, shot: Usd.Stage, stages: Mapping[Element, Usd.Stage]) -> Iterator[Finding]:
    """The animations that move joints their rig does not have. USD ignores these joints, without a word."""
    for element, stage in stages.items():
        bindings = _animation_bindings(stage)
        asset = shot.GetPrimAtPath(element.prim)
        if not bindings or not asset or not asset.IsDefined():
            continue

        loaded = _load(entry, [*bindings, *bindings.values()])
        skeletons: list[Usd.Prim] = []
        for path in bindings:
            skeletons.extend(_skeletons(loaded, path))
        if not skeletons:
            message = f"the rig has no skeleton at {next(iter(bindings))}: the character does not move"
            yield Finding(Level.WARNING, "joints", str(element.file), message)
        for skeleton in skeletons:
            message = _joint_problem(skeleton)
            if message:
                yield Finding(Level.WARNING, "joints", str(element.file), message)


def _joint_problem(skeleton: Usd.Prim) -> str:
    """Why the animation bound to *skeleton* does not move all of it as published, empty when it does."""
    animation = UsdSkel.Animation(UsdSkel.BindingAPI(skeleton).GetInheritedAnimationSource())
    if not animation:
        return ""
    moved = animation.GetJointsAttr().Get()
    if not moved:
        return "the animation does not name its joints: nothing says which one each value moves"

    place = str(skeleton.GetPath())
    rig = UsdSkel.Skeleton(skeleton).GetJointsAttr().Get() or ()
    # USD matches the joints by name: another order is not a problem.
    missing = lost_names({place: tuple(moved)}, {place: tuple(rig)}).get(place)
    if not missing:
        return ""
    others = f" and {len(missing) - 1} more" if len(missing) > 1 else ""
    return f"the rig has no joint {missing[0]}{others}: they do not move, nor what is below them"


def _animation_bindings(stage: Usd.Stage) -> dict[Sdf.Path, Sdf.Path]:
    """Each prim that the element binds to an animation, and that animation."""
    bindings: dict[Sdf.Path, Sdf.Path] = {}
    for prim in stage.TraverseAll():
        for target in UsdSkel.BindingAPI(prim).GetAnimationSourceRel().GetTargets():
            bindings[prim.GetPath()] = target
    return bindings


def _skeletons(stage: Usd.Stage, path: Sdf.Path) -> list[Usd.Prim]:
    prim = stage.GetPrimAtPath(path)
    return list(filter(UsdSkel.Skeleton, Usd.PrimRange(prim))) if prim else []


def _has_mesh(entry: Sdf.Layer, paths: list[Sdf.Path]) -> bool:
    """False for a groom cache, which fits every LOD: only the meshes have some."""
    loaded = _load(entry, paths)
    prims = map(loaded.GetPrimAtPath, paths)
    return any(prim.IsA(UsdGeom.Mesh) for prim in prims)


def _load(entry: Sdf.Layer, paths: list[Sdf.Path]) -> Usd.Stage:
    """The shot with these prims alone: the rest of each character stays unread."""
    return Usd.Stage.OpenMasked(entry, Usd.StagePopulationMask(paths))
