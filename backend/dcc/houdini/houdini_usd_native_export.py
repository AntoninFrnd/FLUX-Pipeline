"""Write one department of an asset or a shot with the native USD export of Houdini.

The artist picks SOP or LOP nodes. A temporary network brings them into LOPs, sets the stage metrics and writes one
file with the USD ROP, then is removed: the scene of the artist stays as it was. Cleaning and checking the file is the
job of the backend.
"""

# hou ships no type stubs.
# pyright: reportMissingImports=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import hou

from dcc.houdini.houdini_usd_materials import complete_materials

DEPARTMENTS = ("model", "look", "rig", "groom", "anim", "cfx", "camera")

# hou ships no type stubs.
_Node = Any

# The name of the top prim does not matter: the backend renames it after the entity.
_ROOT = "/asset"
# A KineFX character: rest geometry, capture pose, animated pose.
_CHARACTER_OUTPUTS = 3
_CHARACTER_IMPORT = "kinefx::sopcharacterimport"


@dataclass(frozen=True)
class _Department:
    """What a department takes from Houdini. LOP nodes are always accepted: they already are USD."""

    takes_geometry: bool = False
    takes_character: bool = False
    is_animated: bool = False


_SETTINGS = {
    "model": _Department(takes_geometry=True, takes_character=True),
    "look": _Department(),
    "rig": _Department(takes_character=True),
    "groom": _Department(takes_geometry=True),
    "anim": _Department(takes_geometry=True, takes_character=True, is_animated=True),
    "cfx": _Department(takes_geometry=True, is_animated=True),
    "camera": _Department(is_animated=True),
}


class NativeUsdError(Exception):
    """The native export or import could not be done; the message says why."""


@dataclass(frozen=True)
class NativeExport:
    file: str
    warnings: list[str]


def export_department(
    department: str,
    nodes: list[str],
    file: str,
    frame_range: tuple[float, float] | None = None,
    meters_per_unit: float = 1.0,
) -> NativeExport:
    """Write in *file* what *nodes* hold for *department*.

    *nodes* are LOP nodes, SOP geometry, or one KineFX character (for anim, optionally followed by the SOP of its
    animated pose). A character picked for the model keeps the prim paths of its rig.
    *frame_range* is only read by the animated departments; without it the current frame is written.
    *meters_per_unit* is the unit of the project: Houdini works in any, the file has to say which.
    Raises NativeUsdError.
    """
    settings = _SETTINGS.get(department)
    if settings is None:
        raise NativeUsdError(f"unknown department: {department!r}")

    try:
        chosen = _find_nodes(nodes)
        with _scene_kept(), _temporary_network("lopnet") as lops, _temporary_network("geo") as sops:
            source = _bring_into_lops(department, settings, chosen, lops, sops, frame_range)
            if source.type().name() == _CHARACTER_IMPORT and frame_range:
                _cover_frames(source, frame_range)
            stage_node = _set_stage_metrics(source, meters_per_unit)
            warnings = _selection_warnings(settings, chosen)
            if department != "camera":
                warnings += _root_warnings(stage_node)
            _write(stage_node, file, frame_range if settings.is_animated else None)
            if department == "look":
                complete_materials(file, stage_node.stage())
    except hou.Error as exc:
        raise NativeUsdError(f"Houdini could not export {department}: {exc.instanceMessage()}") from exc

    return NativeExport(file, warnings)


def _find_nodes(paths: list[str]) -> list[_Node]:
    if not paths:
        raise NativeUsdError("nothing is selected: choose the SOP or LOP nodes to export")
    chosen: list[_Node] = []
    categories: set[str] = set()
    for path in paths:
        node = hou.node(path)
        if node is None:
            raise NativeUsdError(f"the node {path} does not exist")
        chosen.append(node)
        categories.add(node.type().category().name())

    if categories not in ({"Sop"}, {"Lop"}):
        raise NativeUsdError("choose only SOP nodes or only LOP nodes")
    return chosen


@contextmanager
def _scene_kept() -> Generator[None]:
    """Leave the undo list, the current frame and the selection of the artist as they were."""
    frame = hou.frame()
    selected = hou.selectedNodes()
    with hou.undos.disabler():
        try:
            yield
        finally:
            hou.setFrame(frame)
            for node in hou.selectedNodes():
                node.setSelected(False)
            for node in selected:
                node.setSelected(True)


@contextmanager
def _temporary_network(node_type: str) -> Generator[_Node]:
    network = hou.node("/obj").createNode(node_type, "flux_usd_export")
    try:
        yield network
    finally:
        network.destroy()


def _bring_into_lops(
    department: str,
    settings: _Department,
    chosen: list[_Node],
    lops: _Node,
    sops: _Node,
    frame_range: tuple[float, float] | None,
) -> _Node:
    """The LOP node whose stage holds what is exported."""
    if chosen[0].type().category().name() == "Lop":
        return _fetch(chosen, lops)

    if _is_character(chosen[0]) and settings.takes_character:
        return _import_character(chosen, settings.is_animated, lops, sops)

    if not settings.takes_geometry:
        expected = "a KineFX character" if settings.takes_character else "LOP nodes"
        raise NativeUsdError(f"{department} is exported from {expected}")
    return _import_geometry(chosen, lops, sops, frame_range if settings.is_animated else None)


def _is_character(node: _Node) -> bool:
    return len(node.outputConnectors()) >= _CHARACTER_OUTPUTS


def _fetch(chosen: list[_Node], lops: _Node) -> _Node:
    fetched: list[_Node] = []
    for node in chosen:
        fetch = lops.createNode("fetch")
        _set_parms(fetch, loppath=node.path())
        fetched.append(fetch)
    if len(fetched) == 1:
        return fetched[0]

    merge = lops.createNode("merge")
    for index, fetch in enumerate(fetched):
        merge.setInput(index, fetch)
    return merge


def _import_geometry(chosen: list[_Node], lops: _Node, sops: _Node, frame_range: tuple[float, float] | None) -> _Node:
    merge = sops.createNode("object_merge")
    merge.parm("numobj").set(len(chosen))
    # "Into This Object": the transform of each object is kept.
    _set_parms(merge, xformtype="local")
    for index, node in enumerate(chosen, start=1):
        merge.parm(f"objpath{index}").set(node.path())
    geometry = _with_moving_normals(merge, frame_range) if frame_range else merge

    imported = lops.createNode("sopimport")
    _set_parms(
        imported,
        soppath=geometry.path(),
        primpath=_ROOT,
        pathprefix=_ROOT,
        parentprimtype="UsdGeomXform",
        # The default writes a side file that the exported one only sublayers.
        savepath="",
        subdgroup="",
        polygonsassubd=False,
    )
    imported.parm("enable_savepath").set(False)
    return imported


def _with_moving_normals(geometry: _Node, frame_range: tuple[float, float]) -> _Node:
    """Compute the normals again when the points move without them, as after a Point Deform.

    Left as they are, the shot would be lit with the normals of the rest pose: those of the cache, or those of the
    model when the cache has none.
    """
    if not geometry.isTimeDependent() or not _normals_stay_behind(geometry, frame_range):
        return geometry

    on_points = geometry.geometry().findPointAttrib("N") is not None
    normals = geometry.parent().createNode("normal")
    normals.setInput(0, geometry)
    # Curves have no side: only the closed polygons get normals.
    _set_parms(normals, group="@intrinsic:closed=1", grouptype="prims", type="typepoint" if on_points else "typevertex")
    return normals


def _normals_stay_behind(geometry: _Node, frame_range: tuple[float, float]) -> bool:
    start, end = frame_range
    points: set[bytes] = set()
    normals: set[bytes] = set()
    # The middle too: a cycle ends where it starts.
    for frame in (start, (start + end) // 2, end):
        moment = geometry.geometryAtFrame(frame)
        points.add(moment.pointFloatAttribValuesAsString("P"))
        if moment.findVertexAttrib("N") is not None:
            normals.add(moment.vertexFloatAttribValuesAsString("N"))
        elif moment.findPointAttrib("N") is not None:
            normals.add(moment.pointFloatAttribValuesAsString("N"))
        elif _has_curves(moment):
            # New normals would also be written on the curves, as zeros.
            return False
    return len(points) > 1 and len(normals) < len(points)


def _has_curves(geometry: hou.Geometry) -> bool:
    return bool(geometry.globPrims("@intrinsic:closed=0"))


def _import_character(chosen: list[_Node], is_animated: bool, lops: _Node, sops: _Node) -> _Node:
    if len(chosen) > (2 if is_animated else 1):
        raise NativeUsdError("export one character at a time")
    character = chosen[0]
    rest_geometry = _copy_output(character, 0, sops)
    if rest_geometry.geometry().findPrimAttrib("path") is not None:
        rest_geometry = _name_after_path(rest_geometry)
    capture_pose = _copy_output(character, 1, sops)

    # The rig never carries the motion of the scene.
    animated_pose = capture_pose
    if is_animated:
        pose, output = (chosen[1], 0) if len(chosen) > 1 else (character, 2)
        animated_pose = _copy_output(pose, output, sops, is_animated=True)

    imported = lops.createNode(_CHARACTER_IMPORT)
    for name in ("setprimpath", "setskelprimpath", "setanimprimpath"):
        imported.parm(name).set(True)
    _set_parms(
        imported,
        restgeopath=rest_geometry.path(),
        captureposepath=capture_pose.path(),
        animposepath=animated_pose.path(),
        primpath=_ROOT,
        skelprimpath="skeleton",
        animprimpath="animation",
    )
    return imported


def _cover_frames(character: _Node, frame_range: tuple[float, float]) -> None:
    """Import the motion over the frames that are published: by default, only those of the timeline are."""
    start, end = frame_range
    _set_parms(character, cliprangemode="custom", f1=start, f2=end, shiftstart=False)


def _copy_output(node: _Node, output: int, sops: _Node, is_animated: bool = False) -> _Node:
    """A SOP holding one output of *node*.

    The character import takes node paths and silently ignores an output number, and a null cannot be wired to a
    node of another network.
    """
    if node.geometry(output) is None:
        raise NativeUsdError(f"{node.path()} is in error: {' '.join(node.errors())}")
    copy = sops.createNode("python")
    code = f"geo = hou.pwd().geometry()\ngeo.clear()\ngeo.merge(hou.node({node.path()!r}).geometry({output}))\n"
    if is_animated:
        # Houdini only knows whether the first output moves: a pose alone moving would be read once, at one frame.
        code += "hou.frame()\n"
    copy.parm("python").set(code)
    return copy


def _name_after_path(geometry: _Node) -> _Node:
    """A SOP where `name` holds the `path` of each part.

    The geometry import reads both attributes, the character import only `name`: without it, every part of the
    character lands in one mesh.
    """
    renamed = geometry.parent().createNode("python")
    renamed.setInput(0, geometry)
    renamed.parm("python").set(
        "geo = hou.pwd().geometry()\n"
        "names = [path.lstrip('/') for path in geo.primStringAttribValues('path')]\n"
        "if geo.findPrimAttrib('name') is None:\n"
        "    geo.addAttrib(hou.attribType.Prim, 'name', '')\n"
        "geo.setPrimStringAttribValues('name', names)\n"
    )
    return renamed


def _set_stage_metrics(source: _Node, meters_per_unit: float) -> _Node:
    layer = source.parent().createNode("configurelayer")
    layer.setInput(0, source)
    _set_parms(
        layer,
        setupaxis=True,
        upaxis="y",
        setmetersperunit=True,
        metersperunit=meters_per_unit,
        settimepersecond=True,
        timepersecond=hou.fps(),
        setframespersecond=True,
        framespersecond=hou.fps(),
    )
    return layer


def _selection_warnings(settings: _Department, chosen: list[_Node]) -> list[str]:
    """What the file alone cannot tell."""
    if chosen[0].type().category().name() == "Lop":
        return []

    if _is_character(chosen[0]) and settings.takes_character:
        return _transform_warnings(chosen[0].parent())

    warnings: list[str] = []
    for node in chosen:
        geometry = node.geometry()
        if geometry.findPrimAttrib("path") is None and geometry.findPrimAttrib("name") is None:
            warnings.append(f"{node.path()} has no path or name attribute: its prims get automatic names.")
    return warnings


def _transform_warnings(container: _Node) -> list[str]:
    identity = hou.hmath.identityTransform()
    if not isinstance(container, hou.ObjNode) or container.worldTransform().isAlmostEqual(identity):
        return []
    return [f"The transform of {container.path()} is not exported: move the character with its joints."]


def _root_warnings(stage_node: _Node) -> list[str]:
    stage = stage_node.stage()
    if stage is None:
        raise NativeUsdError(f"Houdini could not make the stage: {' '.join(_errors_above(stage_node))}")
    top_prims = stage.GetPseudoRoot().GetChildren()
    names = [prim.GetName() for prim in top_prims if prim.GetTypeName() != "HoudiniLayerInfo"]
    if not names:
        raise NativeUsdError("there is nothing to export in the chosen nodes")
    if len(names) == 1:
        return []
    listed = ", ".join(names)
    return [f"Several top prims ({listed}): their paths may not line up with the other departments."]


def _errors_above(node: _Node) -> list[str]:
    """What the nodes that lead to *node* complain about: the last one only says that its input failed."""
    errors: list[str] = []
    for source in (*node.inputAncestors(), node):
        errors.extend(source.errors())
    return errors


def _write(stage_node: _Node, file: str, frame_range: tuple[float, float] | None) -> None:
    rop = stage_node.parent().createNode("usd_rop")
    rop.setInput(0, stage_node)
    # One file whatever the save paths set in the network of the artist.
    _set_parms(rop, lopoutput=Path(file).as_posix(), savestyle="flattenalllayers", trange="off")
    if frame_range is not None:
        _set_parms(rop, trange="normal", f1=frame_range[0], f2=frame_range[1], f3=1.0)

    rop.parm("execute").pressButton()
    errors = rop.errors()
    if errors:
        raise NativeUsdError(f"the USD ROP failed: {' '.join(errors)}")


def _set_parms(node: _Node, **values: object) -> None:
    """Set parameters over their default expression, ticking the box that enables them when there is one."""
    for name, value in values.items():
        toggle = node.parm(f"enable_{name}")
        if toggle is not None:
            toggle.set(True)
        parm = node.parm(name)
        parm.deleteAllKeyframes()
        parm.set(value)
