"""Do the departments of an asset fit together? A part that left the model leaves a rig and a look without a target.

Each finding says in `where` the file of the department that must publish again.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from pxr import Sdf, Usd, UsdGeom, UsdSkel

from flux_usd.core.component_plan import ComponentPlan
from flux_usd.core.reports import Finding, Level
from flux_usd.services.assembly.variants import Selection, selected, variant_menus, variant_selections

# The only departments with positions of their own: a look has no size.
_PLACED_DEPARTMENTS = ("groom", "rig")


@dataclass(frozen=True)
class _Survey:
    """What the asset shows, all its variants together."""

    prims: set[Sdf.Path] = field(default_factory=set[Sdf.Path])
    misfits: list[str] = field(default_factory=list[str])
    """The skinned parts whose weights are not made for their points."""
    unskinned: list[str] = field(default_factory=list[str])


def check_fit(
    plan: ComponentPlan, departments: dict[str, Usd.Stage], stage: Usd.Stage, selections: list[Selection]
) -> list[Finding]:
    """Every problem between the *departments*; *stage* stacks them, and each of its *selections* is looked at."""
    level = Level.WARNING if plan.use_now else Level.BLOCKING
    survey = _survey(stage, selections)
    return [
        *_check_units(plan, departments, level),
        *_check_parts(plan, departments, survey, level),
        *_check_skin(plan, survey, level),
        *_check_default_variants(plan, departments, stage, selections),
    ]


def _survey(stage: Usd.Stage, selections: list[Selection]) -> _Survey:
    survey = _Survey()
    for selection in selections:
        with selected(stage, selection):
            for prim in stage.Traverse(Usd.PrimIsDefined):
                survey.prims.add(prim.GetPath())
                if not prim.IsA(UsdGeom.PointBased):
                    continue
                if not _is_skinned(prim):
                    survey.unskinned.append(_label(prim, selection))
                elif not _weights_fit(prim):
                    survey.misfits.append(_label(prim, selection))
    return survey


def _check_units(plan: ComponentPlan, departments: dict[str, Usd.Stage], level: Level) -> Iterator[Finding]:
    geometry = departments["geometry"]
    for department in _PLACED_DEPARTMENTS:
        if department not in departments:
            continue
        stage = departments[department]
        unit, expected_unit = UsdGeom.GetStageMetersPerUnit(stage), UsdGeom.GetStageMetersPerUnit(geometry)
        axis, expected_axis = UsdGeom.GetStageUpAxis(stage), UsdGeom.GetStageUpAxis(geometry)
        if axis != expected_axis or not UsdGeom.LinearUnitsAre(unit, expected_unit):
            message = (
                f"{department} is in units of {unit:g} m with {axis} up, the geometry of {expected_unit:g} m with "
                f"{expected_axis} up: USD does not convert"
            )
            yield Finding(level, "units", str(plan.departments[department]), message)


def _check_parts(
    plan: ComponentPlan, departments: dict[str, Usd.Stage], survey: _Survey, level: Level
) -> Iterator[Finding]:
    for department, stage in departments.items():
        missing = sorted(_opinion_paths(stage) - survey.prims)
        if missing:
            message = f"{department} writes on {_first_of(missing)}, which no longer exists in the geometry"
            yield Finding(level, "missingPart", str(plan.departments[department]), message)


def _check_skin(plan: ComponentPlan, survey: _Survey, level: Level) -> Iterator[Finding]:
    if survey.misfits:
        message = f"the skin weights do not match the points of {_first_of(survey.misfits)}"
        yield Finding(level, "skinPoints", str(plan.rig), message)
    if plan.rig and survey.unskinned:
        # Never blocking: a rigid part and a part published as points have no weights either.
        message = f"no skin weights on {_first_of(survey.unskinned)}: still when the body moves"
        yield Finding(Level.WARNING, "noSkin", str(plan.rig), message)


def _check_default_variants(
    plan: ComponentPlan, departments: dict[str, Usd.Stage], stage: Usd.Stage, selections: list[Selection]
) -> Iterator[Finding]:
    asset = stage.GetDefaultPrim()
    # The geometry comes last: a set that the rig repeats to write its weights in it stays a set of the geometry.
    owners: dict[str, str] = {}
    for department, department_stage in departments.items():
        for set_name in variant_menus(variant_selections(department_stage, asset.GetPath())):
            owners[set_name] = department

    for set_name, names in variant_menus(selections).items():
        default = asset.GetVariantSet(set_name).GetVariantSelection()
        if default not in names:
            message = (
                f"no valid default in the variant set {set_name} ({default!r}): it shows nothing until one is picked"
            )
            yield Finding(Level.WARNING, "noDefaultVariant", str(plan.departments[owners[set_name]]), message)


def _opinion_paths(stage: Usd.Stage) -> set[Sdf.Path]:
    """The prims of another department that this one writes on, in any of its variants."""
    paths: set[Sdf.Path] = set()
    for layer in stage.GetLayerStack(includeSessionLayers=False):

        def collect(path: Sdf.Path, layer: Sdf.Layer = layer) -> None:
            if path.IsPrimPath() and layer.GetPrimAtPath(path).specifier == Sdf.SpecifierOver:
                paths.add(path.StripAllVariantSelections())

        layer.Traverse(Sdf.Path.absoluteRootPath, collect)
    return paths


def _is_skinned(prim: Usd.Prim) -> bool:
    return UsdSkel.BindingAPI(prim).GetJointWeightsAttr().HasAuthoredValue()


def _weights_fit(prim: Usd.Prim) -> bool:
    weights = UsdSkel.BindingAPI(prim).GetJointWeightsPrimvar()
    # One set of weights for the whole part, whatever its points: a rigid part.
    if weights.GetInterpolation() == UsdGeom.Tokens.constant:
        return True
    points = UsdGeom.PointBased(prim).GetPointsAttr().Get() or []
    return len(weights.Get()) == len(points) * weights.GetElementSize()


def _label(prim: Usd.Prim, selection: Selection) -> str:
    choices = [f"{set_name}={variant}" for set_name, variant in selection.items()]
    return f"{prim.GetPath()} ({', '.join(choices)})" if choices else str(prim.GetPath())


def _first_of(items: list[str] | list[Sdf.Path]) -> str:
    """The first item and how many follow: a character may have hundreds of parts."""
    return f"{items[0]}, and {len(items) - 1} more" if len(items) > 1 else str(items[0])
