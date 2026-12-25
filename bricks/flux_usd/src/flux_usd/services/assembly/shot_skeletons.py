"""Make the animation of a shot move the skeleton of the rig, and say when it does not.

USD finds the animation from the skeleton, by its path. Each program names the skeleton it exports its own way: made in
Houdini on a rig from Maya, an animation is bound to a prim that the asset does not have, and nothing moves.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping

from pxr import Sdf, Usd, UsdSkel

from flux_usd.core.reports import Finding, Level
from flux_usd.core.shot_plan import Element
from flux_usd.core.signature import lost_names
from flux_usd.services.assembly.layers import open_masked


def connect_to_rig(
    entry: Sdf.Layer, shot: Usd.Stage, stages: Mapping[Element, Usd.Stage], layers: Mapping[Element, Sdf.Layer]
) -> dict[Sdf.Path, Sdf.Path]:
    """Bind the rig to the animations that expect their skeleton elsewhere. Each change is written in *layers*.

    *shot* is the stage of *entry*, without its payloads. Returns the skeleton found for each path that had none.
    """
    connected: dict[Sdf.Path, Sdf.Path] = {}
    for element, stage in stages.items():
        if not _is_cast(shot, element):
            continue
        for bound, animation in _animation_bindings(stage).items():
            if _skeletons(open_masked(entry, [bound]), bound):
                continue
            skeleton = _skeleton_of(entry, element, animation)
            if skeleton:
                _bind(layers[element], skeleton, animation)
                connected[bound] = skeleton
    return connected


def release_cached_points(
    entry: Sdf.Layer, stages: Mapping[Element, Usd.Stage], layers: Mapping[Element, Sdf.Layer]
) -> None:
    """Take off the rig the meshes that a point cache moves. Each change is written in *layers*.

    The points of a cache are already deformed: with its skin weights, the mesh would be deformed twice.
    """
    for element, stage in stages.items():
        cached = [prim.GetPath() for prim in stage.TraverseAll() if prim.HasAttribute("points")]
        if not cached:
            continue
        loaded = open_masked(entry, cached)
        for path in cached:
            mesh = loaded.GetPrimAtPath(path)
            if mesh and UsdSkel.BindingAPI(mesh).GetJointWeightsAttr().HasAuthoredValue():
                _block_weights(layers[element], path)


def _block_weights(layer: Sdf.Layer, mesh: Sdf.Path) -> None:
    # A prim does not keep its stage alive.
    stage = Usd.Stage.Open(layer, Usd.Stage.LoadNone)
    binding = UsdSkel.BindingAPI(stage.OverridePrim(mesh))
    binding.CreateJointIndicesAttr().Block()
    binding.CreateJointWeightsAttr().Block()


def check_joints(
    entry: Sdf.Layer,
    shot: Usd.Stage,
    stages: Mapping[Element, Usd.Stage],
    connected: Mapping[Sdf.Path, Sdf.Path],
) -> Iterator[Finding]:
    """The animations that move joints their rig does not have. USD ignores these joints, without a word."""
    for element, stage in stages.items():
        bindings = _animation_bindings(stage)
        if not bindings or not _is_cast(shot, element):
            continue

        paths = [connected.get(bound, bound) for bound in bindings]
        loaded = open_masked(entry, [*paths, *bindings.values()])
        skeletons: list[Usd.Prim] = []
        for path in paths:
            skeletons.extend(_skeletons(loaded, path))
        if not skeletons:
            message = f"the rig has no skeleton at {paths[0]}: the character does not move"
            yield Finding(Level.WARNING, "joints", str(element.file), message)
        for skeleton in skeletons:
            message = _joint_problem(skeleton)
            if message:
                yield Finding(Level.WARNING, "joints", str(element.file), message)


def _is_cast(shot: Usd.Stage, element: Element) -> bool:
    asset = shot.GetPrimAtPath(element.prim)
    return bool(asset and asset.IsDefined())


def _skeleton_of(entry: Sdf.Layer, element: Element, animation: Sdf.Path) -> Sdf.Path | None:
    """The skeleton of the asset that has every joint of *animation*. With two of them, nothing says which one."""
    loaded = open_masked(entry, [Sdf.Path(element.prim)])
    moved = UsdSkel.Animation(loaded.GetPrimAtPath(animation)).GetJointsAttr().Get()
    if not moved:
        return None
    fitting: list[Sdf.Path] = []
    for skeleton in _skeletons(loaded, Sdf.Path(element.prim)):
        if not _missing_joints(skeleton, moved):
            fitting.append(skeleton.GetPath())
    return fitting[0] if len(fitting) == 1 else None


def _bind(layer: Sdf.Layer, skeleton: Sdf.Path, animation: Sdf.Path) -> None:
    # A prim does not keep its stage alive.
    stage = Usd.Stage.Open(layer, Usd.Stage.LoadNone)
    UsdSkel.BindingAPI.Apply(stage.OverridePrim(skeleton)).CreateAnimationSourceRel().SetTargets([animation])


def _joint_problem(skeleton: Usd.Prim) -> str:
    """Why the animation bound to *skeleton* does not move all of it as published, empty when it does."""
    animation = UsdSkel.Animation(UsdSkel.BindingAPI(skeleton).GetInheritedAnimationSource())
    if not animation:
        return ""
    moved = animation.GetJointsAttr().Get()
    if not moved:
        return "the animation does not name its joints: nothing says which one each value moves"

    missing = _missing_joints(skeleton, moved)
    if not missing:
        return ""
    others = f" and {len(missing) - 1} more" if len(missing) > 1 else ""
    return f"the rig has no joint {missing[0]}{others}: they do not move, nor what is below them"


def _missing_joints(skeleton: Usd.Prim, moved: Iterable[str]) -> list[str]:
    """USD matches the joints by name: another order is not a problem."""
    place = str(skeleton.GetPath())
    rig = UsdSkel.Skeleton(skeleton).GetJointsAttr().Get() or ()
    return list(lost_names({place: tuple(moved)}, {place: tuple(rig)}).get(place, ()))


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
