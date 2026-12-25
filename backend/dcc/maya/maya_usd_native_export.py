"""Write one department of the open Maya scene with Maya's own USD export.

The export is the raw material: the flux_usd brick cleans and checks it afterwards, outside Maya. Only what the file
cannot show any more is checked here, before writing. The selection and the time of the artist are left as they were.
"""

# maya.cmds and pxr ship no type stubs.
# pyright: reportMissingImports=false, reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportAttributeAccessIssue=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

try:
    import maya.cmds as cmds
except ImportError:
    cmds = cast("Any", None)

DEPARTMENTS = ("model", "look", "rig", "groom", "anim", "cfx", "camera")
USD_PLUGIN = "mayaUsdPlugin"
# Older versions do not open the USD that FLUX assembles.
MINIMUM_MAYA = 2026

_COMMON: dict[str, Any] = {
    "selection": True,
    "stripNamespaces": True,
}
_GEOMETRY: dict[str, Any] = {
    **_COMMON,
    "defaultMeshScheme": "none",
    "excludeExportTypes": ["Cameras", "Lights"],
    "filterTypes": ["nurbsCurve", "locator"],
    "includeEmptyTransforms": False,
}
_NO_SKEL: dict[str, Any] = {"exportSkels": "none", "exportSkin": "none", "exportBlendShapes": False}
_SKEL: dict[str, Any] = {"exportSkels": "auto", "exportSkin": "auto", "exportBlendShapes": True}
_NO_MATERIAL: dict[str, Any] = {"shadingMode": "none", "exportMaterials": False}

_SETTINGS: dict[str, dict[str, Any]] = {
    "model": {**_GEOMETRY, **_NO_SKEL, **_NO_MATERIAL, "kind": "component"},
    "look": {
        **_GEOMETRY,
        **_NO_SKEL,
        "shadingMode": "useRegistry",
        "convertMaterialsTo": ["UsdPreviewSurface", "MaterialX"],
        "materialsScopeName": "mtl",
        "exportRelativeTextures": "relative",
    },
    "rig": {**_GEOMETRY, **_SKEL, **_NO_MATERIAL},
    "groom": {**_GEOMETRY, **_NO_SKEL, **_NO_MATERIAL},
    # No blend shape: what they do goes in the points, like every deformation USD cannot carry.
    "anim": {**_GEOMETRY, **_SKEL, **_NO_MATERIAL, "exportBlendShapes": False, "eulerFilter": True},
    "cfx": {**_GEOMETRY, **_NO_SKEL, **_NO_MATERIAL},
    "camera": {**_COMMON, **_NO_MATERIAL, "eulerFilter": True},
}
# A camera may stand still, the motion of an element may not. The other departments are still files.
_MOTION_DEPARTMENTS = ("anim", "cfx")
_TIMED_DEPARTMENTS = (*_MOTION_DEPARTMENTS, "camera")
_SKINNED_DEPARTMENTS = ("rig", "anim")
# What a deformation changes on a mesh.
_DEFORMED = ("points", "normals", "primvars:normals", "extent")

# What UsdSkel carries from a mesh. A tweak only holds moved vertices.
_CARRIED_DEFORMERS = ("skinCluster", "tweak")
# Value of skinCluster.skinningMethod, which the export silently writes as dual quaternion.
_WEIGHT_BLENDED = 2


class NativeUsdError(Exception):
    """Maya cannot write or read the USD; the message says why, for the artist."""


@dataclass(frozen=True)
class NativeExport:
    """The file Maya wrote, and what the artist must know about it."""

    file: str
    warnings: list[str]


def export_department(
    department: str, nodes: list[str], file: str, frame_range: tuple[float, float] | None = None
) -> NativeExport:
    """Write *nodes* and what is under them in *file*, with the settings of *department*.

    *frame_range* is required for anim and cfx, optional for a camera and ignored elsewhere. Raises NativeUsdError.
    """
    require_usd()
    if department not in _SETTINGS:
        raise NativeUsdError(f"unknown department {department!r}, expected one of {', '.join(DEPARTMENTS)}")
    if department in _MOTION_DEPARTMENTS and frame_range is None:
        raise NativeUsdError(f"{department} needs a frame range")
    _require_nodes(nodes)
    _require_distinct_names(nodes)

    reasons = _find_uncarried_deformations(nodes) if department in _SKINNED_DEPARTMENTS else {}

    settings = dict(_SETTINGS[department])
    if frame_range is not None and department in _TIMED_DEPARTMENTS:
        settings["frameRange"] = frame_range
    _run_export(nodes, Path(file), settings)
    if department == "anim" and frame_range is not None and reasons:
        _write_deformed_points(list(reasons), Path(file), frame_range)
    return NativeExport(file, [f"{reason}: the anim writes its points at each frame" for reason in reasons.values()])


def require_usd() -> None:
    """Load Maya's USD plugin. Raises NativeUsdError when this Maya cannot handle USD."""
    version = str(cmds.about(version=True))
    if int(version[:4]) < MINIMUM_MAYA:
        raise NativeUsdError(
            f"USD needs Maya {MINIMUM_MAYA} or newer, this is Maya {version}: use ma, abc, fbx or obj here"
        )
    try:
        cmds.loadPlugin(USD_PLUGIN, quiet=True)
    except RuntimeError as exc:
        raise NativeUsdError(f"the USD plugin of Maya ({USD_PLUGIN}) does not load: {exc}") from exc


def _require_nodes(nodes: list[str]) -> None:
    # An empty list would make cmds.ls answer with the whole scene.
    if not nodes:
        raise NativeUsdError("nothing to export: select what to publish")
    missing = [node for node in nodes if not cmds.objExists(node)]
    if missing:
        raise NativeUsdError(f"not in the scene: {', '.join(missing)}")


def _require_distinct_names(nodes: list[str]) -> None:
    """Maya refuses such an export without saying which names: find them first."""
    seen: dict[str, str] = {}
    for path in cmds.ls(nodes, dag=True, long=True, noIntermediate=True) or []:
        name = "|".join(part.rsplit(":", 1)[-1] for part in path.split("|"))
        other = seen.setdefault(name, path)
        if other != path:
            raise NativeUsdError(
                f"{other} and {path} get the same name once namespaces are removed: rename one of them"
            )


def _find_uncarried_deformations(nodes: list[str]) -> dict[str, str]:
    """The meshes that a skeleton alone would not move as Maya does, by transform, with the reason."""
    reasons: dict[str, str] = {}
    meshes = cmds.ls(nodes, dag=True, long=True, type="mesh", noIntermediate=True) or []
    for mesh in meshes:
        # Stopping at DAG nodes keeps the deformers of a wrap driver out of the wrapped mesh.
        history = cmds.listHistory(mesh, pruneDagObjects=True) or []
        if not history:
            continue
        transform = mesh.rsplit("|", 1)[0]
        name = transform.rsplit("|", 1)[-1]
        for deformer in cmds.ls(history, type="geometryFilter") or []:
            kind = cmds.nodeType(deformer)
            if kind not in _CARRIED_DEFORMERS:
                reasons[transform] = f"{name}: USD does not carry the {kind} {deformer}"
            elif kind == "skinCluster" and cmds.getAttr(f"{deformer}.skinningMethod") == _WEIGHT_BLENDED:
                reasons[transform] = f"{name}: USD has no weight blended skinning ({deformer})"
    return reasons


def _write_deformed_points(transforms: list[str], file: Path, frame_range: tuple[float, float]) -> None:
    """Put in *file* the points that Maya computes for these meshes, at each frame."""
    # Only there once the USD plugin is loaded.
    from pxr import Sdf  # noqa: PLC0415

    with tempfile.TemporaryDirectory(prefix="flux_points_") as folder:
        cache_file = Path(folder) / "points.usdc"
        _run_export(transforms, cache_file, {**_SETTINGS["cfx"], "frameRange": frame_range})
        cache = Sdf.Layer.OpenAsAnonymous(cache_file.as_posix())

    layer = Sdf.Layer.FindOrOpen(file.as_posix())
    for transform in transforms:
        mesh = _usd_path(transform)
        if not cache.GetPrimAtPath(mesh) or not layer.GetPrimAtPath(mesh):
            raise NativeUsdError(f"{transform} did not get its deformed points in the USD")
        for name in _DEFORMED:
            path = f"{mesh}.{name}"
            attribute = cache.GetAttributeAtPath(path)
            if not attribute:
                continue
            Sdf.CopySpec(cache, path, layer, path)
            # A pose held for the whole shot is written once: without a frame it would pass for the rest pose.
            if not layer.ListTimeSamplesForPath(path):
                layer.SetTimeSample(path, frame_range[0], attribute.default)
    layer.Save()


def _usd_path(transform: str) -> str:
    """Where the export writes *transform*, once the namespaces are removed."""
    return "/".join(part.rsplit(":", 1)[-1] for part in transform.split("|"))


def _run_export(nodes: list[str], file: Path, settings: dict[str, Any]) -> None:
    selection = cmds.ls(selection=True, long=True) or []
    time = cmds.currentTime(query=True)
    settings["file"] = file.as_posix()
    settings["defaultUSDFormat"] = "usda" if file.suffix == ".usda" else "usdc"
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        cmds.select(nodes, replace=True)
        cmds.mayaUSDExport(**settings)
    except (OSError, RuntimeError) as exc:
        # Maya keeps the cause for its Script Editor, the exception often says nothing.
        raise NativeUsdError(f"the USD export failed, the Script Editor says why: {exc}") from exc
    finally:
        if selection:
            cmds.select(selection, replace=True)
        else:
            cmds.select(clear=True)
        cmds.currentTime(time)
