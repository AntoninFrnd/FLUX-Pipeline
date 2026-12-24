"""Do the departments of an asset fit together? A part that left the model leaves a rig and a look without a target.

Some changes only show against the file a department was made on: `ComponentPlan.made_on` gives it, and the signatures
of both files are compared.

Each finding says in `where` the file of the department that must publish again.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from pxr import Sdf, Usd, UsdGeom, UsdSkel

from flux_usd.core.component_plan import ComponentPlan
from flux_usd.core.reports import Finding, Level, UsdFileError
from flux_usd.core.signature import Names, Signature, lost_names, prim_of
from flux_usd.infrastructure.usd_files import compose
from flux_usd.services.assembly.variants import (
    Selection,
    is_retired,
    selected,
    variant_menus,
    variant_selections,
)
from flux_usd.services.format.signing import read_signature

# The only departments with positions of their own: a look has no size.
_PLACED_DEPARTMENTS = ("groom", "rig")

_MadeOn = dict[tuple[str, str], Signature | None]
"""The signature that a department (first) knew of another one (second). None: the file is gone, or has no signature."""


@dataclass(frozen=True)
class _Comparison:
    """Something of the department *source* that others cannot lose."""

    code: str
    source: str
    departments: tuple[str, ...]
    names: Callable[[Signature], Names]
    message: str


_COMPARISONS = (
    _Comparison(
        "topology",
        "geometry",
        ("groom", "rig"),
        lambda signature: signature.topology,
        "the points or faces of {places} are not those {department} was made on",
    ),
    _Comparison(
        "uvSets",
        "geometry",
        ("look",),
        lambda signature: signature.uv_sets,
        "{places} no longer has the UV sets {names} that {department} was made on",
    ),
    _Comparison(
        "joints",
        "rig",
        ("groom", "look"),
        lambda signature: signature.joints,
        "{places} no longer has the joints {names} that {department} was made on",
    ),
)


@dataclass(frozen=True)
class _Survey:
    """What the asset shows, all its variants together."""

    prims: set[Sdf.Path] = field(default_factory=set[Sdf.Path])
    misfits: dict[str, str] = field(default_factory=dict[str, str])
    """The parts whose weights are not made for their points, by prim path, with the first variant where they show."""
    unskinned: dict[str, str] = field(default_factory=dict[str, str])
    """The parts without weights, by prim path, with the first variant where they show."""


def check_fit(
    plan: ComponentPlan,
    departments: dict[str, Usd.Stage],
    stage: Usd.Stage,
    selections: list[Selection],
    retired: dict[str, set[str]],
) -> list[Finding]:
    """Every problem between the *departments*; *stage* stacks them, and each of its *selections* is looked at.

    A *retired* variant never makes the asset wait: nobody works on it any more.
    """
    level = Level.WARNING if plan.use_now else Level.BLOCKING
    survey = _survey(stage, selections, retired)
    made_on = _read_made_on(plan, departments)
    return [
        *_check_units(plan, departments, level),
        *_check_parts(plan, departments, survey, level),
        *_check_signatures(plan, departments, made_on, retired, level),
        *_check_weights(plan, departments, survey, level),
        *_check_unskinned(plan, departments, survey, _new_parts(departments, made_on), level),
        *_check_default_variants(plan, departments, stage, selections),
    ]


def _survey(stage: Usd.Stage, selections: list[Selection], retired: dict[str, set[str]]) -> _Survey:
    survey = _Survey()
    for selection in selections:
        with selected(stage, selection):
            for prim in stage.Traverse(Usd.PrimIsDefined):
                survey.prims.add(prim.GetPath())
                if not prim.IsA(UsdGeom.PointBased) or is_retired(selection, retired):
                    continue
                if not _is_skinned(prim):
                    survey.unskinned.setdefault(str(prim.GetPath()), _label(prim, selection))
                elif not _weights_fit(prim):
                    survey.misfits.setdefault(str(prim.GetPath()), _label(prim, selection))
    return survey


def _read_made_on(plan: ComponentPlan, departments: dict[str, Usd.Stage]) -> _MadeOn:
    made_on: _MadeOn = {}
    for department in departments:
        for source, file in plan.made_on.get(department, {}).items():
            try:
                made_on[department, source] = read_signature(compose(file))
            except UsdFileError:
                made_on[department, source] = None
    return made_on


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


def _check_signatures(
    plan: ComponentPlan,
    departments: dict[str, Usd.Stage],
    made_on: _MadeOn,
    retired: dict[str, set[str]],
    level: Level,
) -> Iterator[Finding]:
    signatures = {
        source: read_signature(departments[source]) for source in ("geometry", "rig") if source in departments
    }
    for comparison in _COMPARISONS:
        source = comparison.source
        for department in comparison.departments:
            # Few departments are made on the rig: the one that says nothing about it is not.
            is_expected = source == "geometry" or (department, source) in made_on
            if department not in departments or source not in departments or not is_expected:
                continue

            before, now = made_on.get((department, source)), signatures[source]
            where = str(plan.departments[department])
            if before is None or now is None:
                message = f"{department} was not compared with the {source} it was made on: a change may be missed"
                yield Finding(Level.WARNING, "notCompared", where, message)
                continue

            lost = lost_names(comparison.names(before), comparison.names(now))
            places = [place for place in lost if not _is_retired_place(place, retired)]
            if places:
                names = ", ".join(lost[places[0]])
                message = comparison.message.format(places=_first_of(places), names=names, department=department)
                yield Finding(level, comparison.code, where, message)


def _new_parts(departments: dict[str, Usd.Stage], made_on: _MadeOn) -> set[str]:
    """The parts of the geometry that the rigger never saw; none when nobody can tell."""
    before, now = made_on.get(("rig", "geometry")), read_signature(departments["geometry"])
    if before is None or now is None:
        return set()
    return set(map(prim_of, now.topology)) - set(map(prim_of, before.topology))


def _check_weights(
    plan: ComponentPlan, departments: dict[str, Usd.Stage], survey: _Survey, level: Level
) -> Iterator[Finding]:
    hair = {path for path in survey.misfits if _is_hair(departments, path)}
    for file, is_groom in ((plan.rig, False), (plan.groom, True)):
        labels = [label for path, label in survey.misfits.items() if (path in hair) is is_groom]
        if labels:
            message = f"the skin weights do not match the points of {_first_of(labels)}"
            yield Finding(level, "skinPoints", str(file), message)


def _check_unskinned(
    plan: ComponentPlan, departments: dict[str, Usd.Stage], survey: _Survey, new_parts: set[str], level: Level
) -> Iterator[Finding]:
    if not plan.rig:
        return

    unseen = [label for path, label in survey.unskinned.items() if path in new_parts]
    if unseen:
        message = f"new part without skin weights: {_first_of(unseen)}, it would stay still when the body moves"
        yield Finding(level, "newPart", str(plan.rig), message)
    # The rigger saw the others: a part published as points has no weights on purpose.
    others = [path for path in survey.unskinned if path not in new_parts]
    # Hair without weights is the usual case: each shot has its own cache of it.
    seen = [survey.unskinned[path] for path in others if not _is_hair(departments, path)]
    if seen:
        message = f"no skin weights on {_first_of(seen)}: still when the body moves"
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


def _is_hair(departments: dict[str, Usd.Stage], path: str) -> bool:
    """True when the prim is made by the groom, which also writes its weights."""
    if "groom" not in departments:
        return False
    prim = departments["groom"].GetPrimAtPath(path)
    return bool(prim) and prim.IsDefined()


def _is_retired_place(place: str, retired: dict[str, set[str]]) -> bool:
    for set_name, variants in retired.items():
        if any(f"{{{set_name}={variant}}}" in place for variant in variants):
            return True
    return False


def _is_skinned(prim: Usd.Prim) -> bool:
    return _joint_weights(prim).HasAuthoredValue()


def _joint_weights(prim: Usd.Prim) -> UsdGeom.Primvar:
    """The weights of a part, or the constant ones of a group above: everything in it then follows one joint, rigid."""
    return UsdGeom.PrimvarsAPI(prim).FindPrimvarWithInheritance(UsdSkel.Tokens.primvarsSkelJointWeights)


def _weights_fit(prim: Usd.Prim) -> bool:
    weights = _joint_weights(prim)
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
