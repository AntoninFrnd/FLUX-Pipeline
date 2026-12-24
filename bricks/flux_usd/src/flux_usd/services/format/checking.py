"""Check a department file before it is published: each problem says where it is and why it matters."""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from pxr import Sdf, UsdGeom

from flux_usd.core.departments import Check, Department
from flux_usd.core.reports import Finding, Level, Removal, UsdFileError
from flux_usd.infrastructure.usd_files import external_files, open_copy
from flux_usd.services.format.content import prim_types, remove_foreign_content
from flux_usd.services.format.root import root_path
from flux_usd.services.format.textures import find_textures

# What USD reads when a file gives no frame rate, no unit and no axis.
_DEFAULT_FPS = 24.0
_DEFAULT_METERS_PER_UNIT = 0.01
_DEFAULT_UP_AXIS = "Y"

# Only read from the file that is opened first: they are lost once this file is under another one.
_ROOT_ONLY_METADATA = ("expressionVariables", "colorConfiguration", "colorManagementSystem")


@dataclass(frozen=True)
class Expected:
    """What the project wants of the file."""

    prim: str
    """Name of the asset, `hero`, or in a shot the path of the element, `/assets/char/hero01`."""
    fps: float
    frame_range: tuple[float, float] | None = None
    """Frames an animation must cover, handles included. None: not checked."""
    up_axis: str = "Y"
    meters_per_unit: float = 1.0


@dataclass(frozen=True)
class _Context:
    file: Path
    layer: Sdf.Layer
    root: Sdf.Path
    types: dict[Sdf.Path, str]
    department: Department
    expected: Expected


def check_file(file: Path, department: Department, expected: Expected) -> list[Finding]:
    """Every problem of *file* for *department*, the blocking ones first. An empty list means it is good.

    Raises ValueError when the prim of *expected* is not a prim path.
    """
    root = root_path(expected.prim)
    try:
        layer = open_copy(file)
    except UsdFileError as exc:
        return [Finding(Level.BLOCKING, "unreadable", str(file), str(exc))]

    context = _Context(file, layer, root, prim_types(layer), department, expected)
    findings: list[Finding] = []
    department_checks = [_DEPARTMENT_CHECKS[check] for check in department.checks]
    for check in (*_COMMON_CHECKS, *department_checks):
        findings.extend(check(context))
    return sorted(findings, key=lambda finding: finding.level is not Level.BLOCKING)


def _check_fps(context: _Context) -> Iterator[Finding]:
    info = context.layer.pseudoRoot
    written = [info.GetInfo(key) for key in ("timeCodesPerSecond", "framesPerSecond") if info.HasInfo(key)]
    fps = written[0] if written else _DEFAULT_FPS
    if fps == context.expected.fps:
        return
    origin = "" if written else " (none is written, USD reads 24)"
    yield Finding(
        Level.BLOCKING,
        "fps",
        str(context.file),
        f"{fps:g} frames per second{origin}, the project has {context.expected.fps:g}: "
        "the animation would fall between the frames",
    )


def _check_color_spaces(context: _Context) -> Iterator[Finding]:
    for texture in find_textures(context.layer):
        if not texture.color_space:
            yield Finding(
                Level.BLOCKING,
                "colorSpace",
                str(texture.attribute.path),
                f"{texture.file} has no colour space: its colours would change with the render engine",
            )


def _check_root(context: _Context) -> Iterator[Finding]:
    for path in context.root.GetPrefixes():
        names = [prim.name for prim in context.layer.GetPrimAtPath(path.GetParentPath()).nameChildren]
        if names != [path.name]:
            place = "root prims" if path.IsRootPrimPath() else f"prims of {path.GetParentPath()}:"
            yield _file_warning(context, "root", f"{place} {names}, expected only {path.name}")
            break

    name = context.root.GetPrefixes()[0].name
    if context.layer.defaultPrim != name:
        message = (
            f"the default prim is {context.layer.defaultPrim!r}, expected {name!r}: a reference would load nothing"
        )
        yield _file_warning(context, "defaultPrim", message)

    root = context.layer.GetPrimAtPath(context.root)
    if root is None:
        return
    department = context.department
    if root.kind != department.kind:
        yield _warning("kind", root, f"kind {root.kind!r}, expected {department.kind!r}")
    if root.typeName not in department.root_types:
        yield _warning("rootType", root, f"type {root.typeName!r}, expected {department.root_types[0]!r}")


def _check_units(context: _Context) -> Iterator[Finding]:
    info = context.layer.pseudoRoot
    up_axis = info.GetInfo("upAxis") if info.HasInfo("upAxis") else _DEFAULT_UP_AXIS
    if up_axis != context.expected.up_axis:
        yield _file_warning(context, "upAxis", f"up axis {up_axis}, the project has {context.expected.up_axis}")

    unit = info.GetInfo("metersPerUnit") if info.HasInfo("metersPerUnit") else _DEFAULT_METERS_PER_UNIT
    if not UsdGeom.LinearUnitsAre(unit, context.expected.meters_per_unit):
        yield _file_warning(
            context,
            "metersPerUnit",
            f"one unit is {unit:g} m, the project has {context.expected.meters_per_unit:g}: "
            "USD does not convert, the size would be wrong",
        )


def _check_root_only_metadata(context: _Context) -> Iterator[Finding]:
    for key in _ROOT_ONLY_METADATA:
        if context.layer.pseudoRoot.HasInfo(key):
            message = f"{key} is lost when another file reads this one"
            yield _file_warning(context, "rootOnlyMetadata", message)


def _check_external_files(context: _Context) -> Iterator[Finding]:
    for external in external_files(context.layer, context.file.parent):
        if not external.exists:
            yield Finding(Level.WARNING, "missingFile", external.path, "the file does not exist")
        if external.is_absolute:
            yield Finding(Level.WARNING, "absolutePath", external.path, "an absolute path breaks on another machine")

    for path in sorted(set(context.layer.GetCompositionAssetDependencies()) - {""}):
        yield Finding(Level.WARNING, "otherUsd", path, "read by this file, its content is neither cleaned nor checked")


def _check_foreign_content(context: _Context) -> Iterator[Finding]:
    scratch = Sdf.Layer.CreateAnonymous()
    scratch.TransferContent(context.layer)

    # One finding per kind of thing: a character may have hundreds of meshes.
    by_what: dict[str, list[Removal]] = {}
    for removal in remove_foreign_content(scratch, context.department):
        by_what.setdefault(removal.what, []).append(removal)
    for what, removals in by_what.items():
        others = f", and {len(removals) - 1} more" if len(removals) > 1 else ""
        message = f"{what} does not belong to {context.department.name}{others}"
        yield Finding(Level.WARNING, "foreignContent", removals[0].prim, message)


def _check_needed_content(context: _Context) -> Iterator[Finding]:
    needs = context.department.needs
    if needs and not needs & set(context.types.values()):
        yield _file_warning(context, "empty", f"nothing to publish for {context.department.name}")


def _check_hidden_prims(context: _Context) -> Iterator[Finding]:
    for visibility in _attributes(context.layer, "visibility"):
        if visibility.default == UsdGeom.Tokens.invisible:
            yield _warning("hidden", visibility.owner, "hidden in the scene and still published: a leftover to delete?")


def _check_curves(context: _Context) -> Iterator[Finding]:
    for counts in _attributes(context.layer, "curveVertexCounts"):
        curves = counts.owner
        points = curves.attributes.get("points")
        if points is None or not points.default or not counts.default:
            yield _warning("emptyCurves", curves, "curves without points: nothing grows there")
        elif sum(counts.default) != len(points.default):
            message = f"{sum(counts.default)} points in the curves, {len(points.default)} written: they are not drawn"
            yield _warning("curvePoints", curves, message)


def _check_materials(context: _Context) -> Iterator[Finding]:
    for material in _prims_of_type(context, "Material"):
        if not any(_is_surface_output(output) for output in material.attributes):
            yield _warning("noSurface", material, "the material has no connected surface output, it renders as nothing")

    for binding in _relationships(context.layer, "material:binding"):
        for target in binding.targetPathList.GetAddedOrExplicitItems():
            if context.types.get(target) != "Material":
                yield _warning("missingMaterial", binding, f"bound to {target}, which is not a material of this file")


def _is_surface_output(output: Sdf.AttributeSpec) -> bool:
    is_surface = output.name.startswith("outputs:") and output.name.endswith("surface")
    return is_surface and bool(output.connectionPathList.GetAddedOrExplicitItems())


def _check_skin(context: _Context) -> Iterator[Finding]:
    skinned = [spec.owner for spec in _attributes(context.layer, "primvars:skel:jointWeights")]
    if not skinned:
        yield _file_warning(context, "noSkin", "no mesh has skin weights: nothing follows the skeleton")

    bound: set[Sdf.Path] = set()
    for binding in _relationships(context.layer, "skel:skeleton"):
        for target in binding.targetPathList.GetAddedOrExplicitItems():
            if context.types.get(target) == "Skeleton":
                bound.add(binding.path.GetPrimPath().StripAllVariantSelections())
    for mesh in skinned:
        # The binding is inherited from the prims above.
        if not bound & set(mesh.path.StripAllVariantSelections().GetPrefixes()):
            yield _warning("noSkeleton", mesh, "skin weights without a skeleton of this file: the mesh does not deform")


def _check_animation(context: _Context) -> Iterator[Finding]:
    if not context.layer.ListAllTimeSamples():
        yield _file_warning(
            context, "empty", f"nothing to publish for {context.department.name}: no value changes with time"
        )

    sources: set[Sdf.Path] = set()
    for binding in _relationships(context.layer, "skel:animationSource"):
        sources.update(binding.targetPathList.GetAddedOrExplicitItems())
    for animation in _prims_of_type(context, "SkelAnimation"):
        if animation.path.StripAllVariantSelections() not in sources:
            yield _warning("unusedAnimation", animation, "no skeleton uses this animation: the character does not move")


def _check_frame_range(context: _Context) -> Iterator[Finding]:
    times = context.layer.ListAllTimeSamples()
    if context.expected.frame_range is None or not times:
        return
    first, last = context.expected.frame_range
    if times[0] > first or times[-1] < last:
        message = f"frames {times[0]:g} to {times[-1]:g}, expected {first:g} to {last:g} with the handles"
        yield _file_warning(context, "frameRange", message)


def _check_single_camera(context: _Context) -> Iterator[Finding]:
    cameras = _prims_of_type(context, "Camera")
    if len(cameras) > 1:
        names = ", ".join(camera.name for camera in cameras)
        yield _file_warning(context, "severalCameras", f"{len(cameras)} cameras ({names}): the render needs one")


_RunCheck = Callable[[_Context], Iterator[Finding]]

_COMMON_CHECKS: tuple[_RunCheck, ...] = (
    _check_fps,
    _check_color_spaces,
    _check_root,
    _check_units,
    _check_root_only_metadata,
    _check_external_files,
    _check_foreign_content,
    _check_needed_content,
)
_DEPARTMENT_CHECKS: dict[Check, _RunCheck] = {
    Check.HIDDEN_PRIMS: _check_hidden_prims,
    Check.CURVES: _check_curves,
    Check.MATERIALS: _check_materials,
    Check.SKIN: _check_skin,
    Check.ANIMATION: _check_animation,
    Check.FRAME_RANGE: _check_frame_range,
    Check.SINGLE_CAMERA: _check_single_camera,
}


def _warning(code: str, spec: Sdf.Spec, message: str) -> Finding:
    return Finding(Level.WARNING, code, str(spec.path), message)


def _file_warning(context: _Context, code: str, message: str) -> Finding:
    return Finding(Level.WARNING, code, str(context.file), message)


def _prims_of_type(context: _Context, prim_type: str) -> list[Sdf.PrimSpec]:
    prims: list[Sdf.PrimSpec] = []
    for path, found_type in context.types.items():
        prim = context.layer.GetPrimAtPath(path)
        # None: the prim only exists inside a variant.
        if found_type == prim_type and prim is not None:
            prims.append(prim)
    return prims


def _relationships(layer: Sdf.Layer, name: str) -> list[Sdf.RelationshipSpec]:
    return [layer.GetRelationshipAtPath(path) for path in _property_paths(layer, name)]


def _attributes(layer: Sdf.Layer, name: str) -> list[Sdf.AttributeSpec]:
    return [layer.GetAttributeAtPath(path) for path in _property_paths(layer, name)]


def _property_paths(layer: Sdf.Layer, name: str) -> list[Sdf.Path]:
    paths: list[Sdf.Path] = []

    def collect(path: Sdf.Path) -> None:
        if path.IsPrimPropertyPath() and path.name == name:
            paths.append(path)

    layer.Traverse(Sdf.Path.absoluteRootPath, collect)
    return paths
