"""Build the component: one small file that every decor and shot reads instead of the files of the departments.

`component.usda` is what the others reference. It loads `payload.usda`, which stacks the department files. Two files so
that a heavy shot opens without its geometry: what must be known before loading (kind, size, variant names) is in the
first one. Both only hold paths, so new work behind a `live/` pointer shows up without building again.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from pathlib import Path

from pxr import Kind, Sdf, Usd, UsdGeom

from flux_usd.core.component_plan import ComponentPlan
from flux_usd.core.reports import BuildReport, Finding, Level, UsdFileError
from flux_usd.infrastructure.usd_files import compose, write_layer
from flux_usd.services.assembly.fitting import check_fit
from flux_usd.services.assembly.variants import variant_menus, variant_selections

COMPONENT_FILE = "component.usda"
PAYLOAD_FILE = "payload.usda"

# USD reads these on the opened file only, never through the files it loads.
_ROOT_METADATA = ("upAxis", "metersPerUnit", "timeCodesPerSecond", "framesPerSecond")


def build_component(plan: ComponentPlan, folder: Path) -> BuildReport:
    """Write the component of *plan* in *folder*, or nothing when a department is unreadable or does not fit the others.

    A component already on disk is then not touched, but it still follows its `live/` paths: to keep the versions that
    go together, the caller builds again with the paths of those versions. Raises ValueError when the name is not a
    prim name, UsdFileError when a file cannot be written.
    """
    if not Sdf.Path.IsValidIdentifier(plan.name):
        raise ValueError(f"not a valid prim name: {plan.name!r}")

    departments, findings = _open_departments(plan)
    if findings:
        return BuildReport([], findings)

    stage = _stack(plan, departments)
    selections = variant_selections(stage, stage.GetDefaultPrim().GetPath())
    findings = check_fit(plan, departments, stage, selections)
    if any(finding.level is Level.BLOCKING for finding in findings):
        return BuildReport([], findings)

    component = folder / COMPONENT_FILE
    payload = folder / PAYLOAD_FILE
    # The payload first: the component must never load a file that is not there yet.
    write_layer(_payload_layer(plan, departments["geometry"]), folder, payload)
    write_layer(_component_layer(plan, departments["geometry"], variant_menus(selections)), folder, component)
    return BuildReport([str(component), str(payload)], findings)


def _open_departments(plan: ComponentPlan) -> tuple[dict[str, Usd.Stage], list[Finding]]:
    stages: dict[str, Usd.Stage] = {}
    findings: list[Finding] = []
    for department, file in plan.departments.items():
        try:
            stage = compose(file)
        except UsdFileError as exc:
            findings.append(Finding(Level.BLOCKING, "unreadable", str(file), str(exc)))
            continue
        # A pointer to a missing version opens without an error, and holds nothing.
        if stage.GetPrimAtPath(f"/{plan.name}"):
            stages[department] = stage
        else:
            message = f"no prim /{plan.name}: another name, or the version it points at is missing or unreadable"
            findings.append(Finding(Level.BLOCKING, "root", str(file), message))
    return stages, findings


def _stack(plan: ComponentPlan, departments: dict[str, Usd.Stage]) -> Usd.Stage:
    layer = Sdf.Layer.CreateAnonymous()
    layer.defaultPrim = plan.name
    # The copies just read, not the paths: USD could answer with an older content of a pointer.
    layer.subLayerPaths = [stage.GetRootLayer().identifier for stage in departments.values()]
    return Usd.Stage.Open(layer)


def _payload_layer(plan: ComponentPlan, geometry: Usd.Stage) -> Sdf.Layer:
    layer = _new_layer(plan, geometry)
    for file in plan.departments.values():
        layer.subLayerPaths.append(file.absolute().as_posix())
    return layer


def _component_layer(plan: ComponentPlan, geometry: Usd.Stage, menus: dict[str, list[str]]) -> Sdf.Layer:
    layer = _new_layer(plan, geometry)
    # No type on the root: it would hide the SkelRoot of the rig.
    root = Sdf.PrimSpec(layer, plan.name, Sdf.SpecifierDef)
    root.kind = Kind.Tokens.component
    root.assetInfo = {"name": plan.name, "identifier": Sdf.AssetPath(f"./{COMPONENT_FILE}")}
    root.payloadList.Prepend(Sdf.Payload(f"./{PAYLOAD_FILE}"))

    _add_class(root)
    _add_menus(root, menus)
    _add_size(root, geometry)
    return layer


def _new_layer(plan: ComponentPlan, geometry: Usd.Stage) -> Sdf.Layer:
    """An empty layer on the root prim, axis, units and frame rate of the geometry."""
    layer = Sdf.Layer.CreateAnonymous()
    layer.defaultPrim = plan.name
    metadata = geometry.GetRootLayer().pseudoRoot
    for key in _ROOT_METADATA:
        if metadata.HasInfo(key):
            layer.pseudoRoot.SetInfo(key, metadata.GetInfo(key))
    return layer


def _add_class(root: Sdf.PrimSpec) -> None:
    """An empty class: one opinion on it in a shot reaches every copy of the asset."""
    classes = Sdf.PrimSpec(root.layer, "__class__", Sdf.SpecifierClass)
    asset_class = Sdf.PrimSpec(classes, root.name, Sdf.SpecifierClass)
    root.inheritPathList.Prepend(asset_class.path)


def _add_menus(root: Sdf.PrimSpec, menus: dict[str, list[str]]) -> None:
    """The variant names, still shown when the payload is not loaded. The default stays the choice of the department."""
    for set_name, names in menus.items():
        variant_set = Sdf.VariantSetSpec(root, set_name)
        root.variantSetNameList.Append(set_name)
        for name in names:
            Sdf.VariantSpec(variant_set, name)


def _add_size(root: Sdf.PrimSpec, geometry: Usd.Stage) -> None:
    """The box drawn while the payload is not loaded: the geometry at rest, with its default variants."""
    # Not measured with the rig: USD then gives the size of the skeleton.
    asset = UsdGeom.ModelAPI(geometry.GetPrimAtPath(root.path))
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), UsdGeom.Imageable.GetOrderedPurposeTokens())

    root.SetInfo("apiSchemas", Sdf.TokenListOp.Create(prependedItems=["GeomModelAPI"]))
    extents = Sdf.AttributeSpec(root, UsdGeom.Tokens.extentsHint, Sdf.ValueTypeNames.Float3Array)
    extents.default = asset.ComputeExtentsHint(cache)
