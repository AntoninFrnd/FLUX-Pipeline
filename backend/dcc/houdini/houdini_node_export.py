"""Write what one Houdini node shows in an abc, fbx, obj, usd or bgeo file.

FLUX imports this module inside Houdini. A ROP is cooked as it is; for any other node a ROP is created, wired, cooked
and removed, so the scene of the artist stays as it was. What the file must hold is what the artist sees: the
transform of the object, the camera, the motion. What a format cannot hold is refused or said in the warnings.
"""

# hou ships no type stubs.
# pyright: reportMissingImports=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportUnknownParameterType=false

from __future__ import annotations

import re
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import hou

# hou ships no type stubs.
_Node = Any

_USD_EXTS = (".usd", ".usda", ".usdc")
_IMAGE_EXTS = (".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".rat")
_CAMERA_EXTS = (".abc", ".fbx", *_USD_EXTS)
# A SOP may carry the name of a ROP (`alembic` reads a file): only these SOP and LOP types write one.
_WRITER_NODES = ("rop_geometry", "rop_alembic", "rop_fbx", "usdexport", "usd_rop", "rop_comp", "rop_image")
_OUTPUT_PARMS = ("sopoutput", "outputfilepath", "filename", "lopoutput", "file", "picture")
# Where a shot keeps its cameras.
_CAMERA_FOLDER = "/cameras"
_PASS_THROUGH = ("null", "output")
# Rest geometry, capture pose, animated pose.
_CHARACTER_INPUTS = 3
# What makes the picture of a camera, baked with its motion.
_LENS_PARMS = ("resx", "resy", "aspect", "focal", "aperture", "near", "far", "focus", "fstop")


class _RefusedError(Exception):
    """The file would not hold what the artist sees; the message says why and what to do."""


@dataclass
class _Writer:
    """The ROP that writes the file, and what has to be said about it."""

    rop: _Node
    parm: str = ""
    forced: dict[str, object] = field(default_factory=dict)
    """ROP parameters that the options of the artist do not change."""
    warnings: list[str] = field(default_factory=list)


def export_node(
    node_path: str,
    extension: str,
    output: str,
    rop_parms: dict[str, str],
    frame_range: tuple[float, ...] | None = None,
    options: dict[str, object] | None = None,
    attr_filter: dict[str, Any] | None = None,
) -> dict[str, object]:
    """Write *output* from the node *node_path*.

    *rop_parms* names the output parameter of each ROP type. *options* are ROP parameters, skipped when the ROP does
    not have them. *attr_filter* is ``{"mode": "keep"|"remove", "names": [...]}`` for the point attributes of a SOP.
    Returns {"ok": True, "rop": path of a ROP of the artist or None, "warnings": [...]}; raises when nothing
    faithful can be written.
    """
    node = hou.node(node_path)
    if node is None:
        raise RuntimeError(f"Node not found: {node_path}")
    Path(output).parent.mkdir(parents=True, exist_ok=True)

    with _temporary_nodes() as temporary:
        writer = _find_writer(node, extension, rop_parms, frame_range, attr_filter or {}, temporary)
        _set_output(writer, output)
        _set_options(writer.rop, {**(options or {}), **writer.forced})
        _cook(writer.rop, node, frame_range)
        kept = None if writer.rop in temporary else writer.rop.path()

    return {"ok": True, "rop": kept, "warnings": writer.warnings}


@contextmanager
def _temporary_nodes() -> Generator[list[_Node]]:
    """The nodes created for one export, removed after it."""
    nodes: list[_Node] = []
    try:
        yield nodes
    finally:
        for node in reversed(nodes):
            node.destroy()


def _create(parent: _Node, node_type: str, temporary: list[_Node], name: str = "flux_export") -> _Node:
    node = parent.createNode(node_type, node_name=name)
    temporary.append(node)
    return node


def _find_writer(
    node: _Node,
    extension: str,
    rop_parms: dict[str, str],
    frame_range: tuple[float, ...] | None,
    attr_filter: dict[str, Any],
    temporary: list[_Node],
) -> _Writer:
    category = node.type().category().name()
    type_name = node.type().name()
    if type_name in rop_parms and (category == "Driver" or type_name in _WRITER_NODES):
        return _Writer(node, rop_parms[type_name])

    child_category = node.childTypeCategory()
    if category == "Lop" or (child_category is not None and child_category.name() == "Lop"):
        return _lop_writer(node, extension, temporary)

    if category == "Object" and type_name == "cam":
        return _camera_writer(node, extension, frame_range, temporary)

    if category == "Cop":
        return _image_writer(node, extension, temporary)

    if category == "Sop":
        return _sop_writer(node, extension, frame_range, attr_filter, temporary)

    if child_category is None or child_category.name() != "Sop":
        raise _RefusedError(f"Choisis un SOP, un objet geo, une caméra ou une image Copernicus ({node.path()} est un {type_name}).")

    shown = node.renderNode() or node.displayNode()
    if shown is None:
        raise _RefusedError(f"Aucun SOP à exporter dans {node.path()}.")
    if extension == ".fbx" and _character_inputs(shown) is None:
        return _fbx_object_writer(node, shown, frame_range, temporary)
    return _sop_writer(shown, extension, frame_range, attr_filter, temporary)


def _lop_writer(node: _Node, extension: str, temporary: list[_Node]) -> _Writer:
    """A LOP, or a LOP network such as /stage: a USD ROP wired to it."""
    if extension not in _USD_EXTS:
        raise _RefusedError(f"Un node LOP s'exporte seulement en USD (pas en {extension}).")

    is_lop = node.type().category().name() == "Lop"
    source = node if is_lop else node.displayNode()
    if source is None:
        raise _RefusedError(f"Aucun LOP à exporter dans {node.path()}.")

    rop = _create(source.parent(), "usd_rop", temporary)
    rop.setFirstInput(source)
    return _Writer(rop, "lopoutput")


def _image_writer(cop: _Node, extension: str, temporary: list[_Node]) -> _Writer:
    """A Copernicus node: an image ROP wired to it."""
    if extension not in _IMAGE_EXTS:
        raise _RefusedError(f"Une image ne tient pas dans un {extension} : choisis exr, png, jpg ou tif.")

    rop = _create(cop.parent(), "rop_image", temporary)
    rop.setFirstInput(cop)
    return _Writer(rop, "copoutput")


def _camera_writer(
    camera: _Node, extension: str, frame_range: tuple[float, ...] | None, temporary: list[_Node]
) -> _Writer:
    """A camera has no geometry: its SOP is only the icon of the viewport."""
    if extension not in _CAMERA_EXTS:
        raise _RefusedError(f"Une caméra ne tient pas dans un {extension} : choisis abc, usd ou fbx.")

    if extension == ".abc":
        rop = _create(hou.node("/out"), "alembic", temporary)
        # From the root of /obj, so every parent of the camera is in the archive.
        rop.parm("root").set("/obj")
        rop.parm("objects").set(camera.path())
        return _Writer(rop, "filename", forced={"trange": 1})

    if extension == ".fbx":
        baked = _baked_object(camera, "cam", frame_range, temporary)
        _bake(baked, camera, _LENS_PARMS, frame_range)
        rop = _create(hou.node("/out"), "filmboxfbx", temporary)
        rop.parm("startnode").set(baked.path())
        return _Writer(rop, "sopoutput")

    network = _create(hou.node("/obj"), "lopnet", temporary)
    imported = _create(network, "sceneimport", temporary)
    imported.parm("objects").set(camera.path())
    imported.parm("objdestpath").set(_CAMERA_FOLDER)
    rop = _create(network, "usd_rop", temporary)
    rop.setInput(0, imported)
    return _Writer(rop, "lopoutput")


def _sop_writer(
    sop: _Node,
    extension: str,
    frame_range: tuple[float, ...] | None,
    attr_filter: dict[str, Any],
    temporary: list[_Node],
) -> _Writer:
    """A ROP wired to the SOP: a ROP left without input writes the whole /obj (abc) or the displayed node (fbx)."""
    warnings = _lost_by_format(sop, extension)
    character = _character_inputs(sop) if extension == ".fbx" else None
    if character is not None:
        return _character_writer(sop, character, frame_range, warnings, temporary)

    source_object = _object_of(sop)
    network = _temporary_object(source_object, temporary)
    tail = _merge_into(network, _filter_attributes(sop, attr_filter, temporary), sop.name(), temporary)

    if extension == ".abc":
        writer = _Writer(_create(network, "rop_alembic", temporary), "filename")
    elif extension == ".fbx":
        writer = _Writer(_create(network, "rop_fbx", temporary), "sopoutput")
        # Without a vertex cache an FBX holds one pose only. The cache is the .fpc folder beside the file.
        if frame_range is not None and tail.isTimeDependent():
            writer.forced["deformsasvcs"] = True
    elif extension in _USD_EXTS:
        # A rop_geometry would write classic geometry under a .usd name. The top prim is named after the object.
        writer = _Writer(_create(network, "usdexport", temporary), "lopoutput")
        writer.rop.parm("pathprefix").set("/" + source_object.name())
    else:
        writer = _Writer(_create(network, "rop_geometry", temporary), "sopoutput", forced={"xformtype": "none"})

    writer.rop.setFirstInput(tail)
    writer.warnings = warnings
    return writer


def _fbx_object_writer(
    geo_object: _Node, shown: _Node, frame_range: tuple[float, ...] | None, temporary: list[_Node]
) -> _Writer:
    """A whole geo object, with its motion: the Filmbox ROP of /out (a rop_geometry cannot write FBX)."""
    warnings = _lost_by_format(shown, ".fbx")
    baked = _baked_object(geo_object, "geo", frame_range, temporary)
    # The geometry as it is: the baked object carries the transform.
    _merge_into(baked, shown, shown.name(), temporary, "none")

    writer = _Writer(_create(hou.node("/out"), "filmboxfbx", temporary), "sopoutput", warnings=warnings)
    writer.rop.parm("startnode").set(baked.path())
    if frame_range is not None and shown.isTimeDependent():
        writer.forced["deformsasvcs"] = True
    return writer


def _character_inputs(sop: _Node) -> list[Any] | None:
    """The three connections of the bone deformation that *sop* shows, None when it is not a KineFX character."""
    while sop.type().nameComponents()[2] in _PASS_THROUGH and sop.inputs():
        sop = sop.inputs()[0]
    connections = sop.inputConnections()
    if sop.type().nameComponents()[2] != "bonedeform" or len(connections) != _CHARACTER_INPUTS:
        return None
    return sorted(connections, key=lambda connection: connection.inputIndex())


def _character_writer(
    sop: _Node,
    inputs: list[Any],
    frame_range: tuple[float, ...] | None,
    warnings: list[str],
    temporary: list[_Node],
) -> _Writer:
    """Skeleton, skin and animation: a moving character without a vertex cache."""
    network = _temporary_object(_object_of(sop), temporary)
    rop = _create(network, "kinefx::rop_fbxcharacteroutput", temporary)
    for index, connection in enumerate(inputs):
        source = connection.inputNode()
        # An object merge reads one output: a null picks the wired one.
        picked = _create(source.parent(), "null", temporary, "flux_output")
        picked.setInput(0, source, connection.outputIndex())
        # Only the animated pose takes the transform of the object: the skin follows its joints.
        is_pose = index == _CHARACTER_INPUTS - 1
        merged = _merge_into(network, picked, source.name(), temporary, "local" if is_pose else "none")
        if index == 0:
            merged = _named_skin(network, merged, temporary)
        if is_pose:
            merged = _with_clip_info(network, merged, frame_range, temporary)
        rop.setInput(index, merged)
    return _Writer(rop, "outputfilepath", warnings=warnings)


def _named_skin(network: _Node, skin: _Node, temporary: list[_Node]) -> _Node:
    """The character ROP refuses a skin without name nor path: it then takes the name of its object, as one mesh."""
    geometry = skin.geometry()
    if geometry.findPrimAttrib("name") is not None or geometry.findPrimAttrib("path") is not None:
        return skin

    named = _create(network, "attribwrangle", temporary, "flux_name")
    named.setFirstInput(skin)
    named.parm("class").set("primitive")
    named.parm("snippet").set(f's@name = "{network.name()}";')
    return named


def _with_clip_info(
    network: _Node, pose: _Node, frame_range: tuple[float, ...] | None, temporary: list[_Node]
) -> _Node:
    """The character ROP needs the name, rate and length of the clip; only an imported animation brings them."""
    if pose.geometry().findGlobalAttrib("clipinfo") is not None:
        return pose

    start, end = frame_range[:2] if frame_range is not None else (hou.frame(), hou.frame())
    seconds = f"set({hou.frameToTime(start)!r}, {hou.frameToTime(end)!r})"
    info = _create(network, "attribwrangle", temporary, "flux_clip")
    info.setFirstInput(pose)
    info.parm("class").set("detail")
    info.parm("snippet").set(
        'dict clip; clip["name"] = "Take 001";'
        f' clip["rate"] = {hou.fps()!r}; clip["source_rate"] = {hou.fps()!r};'
        f' clip["range"] = {seconds}; clip["source_range"] = {seconds};'
        " d@clipinfo = clip;"
    )
    return info


def _temporary_object(source: _Node, temporary: list[_Node]) -> _Node:
    """A geo object at the origin, named as *source* so the file keeps the names of the artist."""
    holder = _create(hou.node("/obj"), "subnet", temporary)
    return _create(holder, "geo", temporary, source.name())


def _merge_into(network: _Node, sop: _Node, name: str, temporary: list[_Node], transform: str = "local") -> _Node:
    """*sop* read into *network*; "local" places it in the world, still and animated, "none" takes it as it is."""
    merge = _create(network, "object_merge", temporary, name)
    merge.parm("objpath1").set(sop.path())
    merge.parm("xformtype").set(transform)
    return merge


def _baked_object(
    source: _Node, node_type: str, frame_range: tuple[float, ...] | None, temporary: list[_Node]
) -> _Node:
    """An object that moves as *source* does in the world: the Filmbox ROP loses the parents of what it writes."""
    holder = _create(hou.node("/obj"), "subnet", temporary)
    baked = _create(holder, node_type, temporary, source.name())
    frames = _frames(frame_range)
    for frame in frames:
        parts = source.worldTransformAtTime(hou.frameToTime(frame)).explode()
        for prefix, part in (("t", "translate"), ("r", "rotate"), ("s", "scale")):
            for axis, value in zip("xyz", parts[part]):
                _set_at(baked.parm(prefix + axis), value, frame, frame_range is not None)
    return baked


def _bake(node: _Node, source: _Node, names: tuple[str, ...], frame_range: tuple[float, ...] | None) -> None:
    for name in names:
        parm = source.parm(name)
        if parm is None or node.parm(name) is None:
            continue
        for frame in _frames(frame_range):
            _set_at(node.parm(name), parm.evalAtFrame(frame), frame, frame_range is not None)


def _frames(frame_range: tuple[float, ...] | None) -> list[float]:
    """The frames written, the current one without a range."""
    if frame_range is None:
        return [hou.frame()]
    start, end = frame_range[:2]
    step = frame_range[2] if len(frame_range) > 2 else 1
    count = int((end - start) / step) + 1
    return [start + index * step for index in range(count)]


def _set_at(parm: _Node, value: float, frame: float, is_animated: bool) -> None:
    if not is_animated:
        parm.set(value)
        return
    key = hou.Keyframe()
    key.setFrame(frame)
    key.setValue(value)
    key.setExpression("linear()")
    parm.setKeyframe(key)


def _filter_attributes(sop: _Node, attr_filter: dict[str, Any], temporary: list[_Node]) -> _Node:
    names = [name for name in attr_filter.get("names", []) if name]
    if not names:
        return sop

    delete = _create(sop.parent(), "attribdelete", temporary, "flux_attr_filter")
    delete.setFirstInput(sop)
    if attr_filter.get("mode") == "keep":
        delete.parm("negate").set(True)
        if "P" not in names:
            names.append("P")
    delete.parm("ptdel").set(" ".join(names))
    return delete


def _object_of(sop: _Node) -> _Node:
    node = sop.parent()
    while not isinstance(node, hou.ObjNode):
        node = node.parent()
    return node


def _lost_by_format(sop: _Node, extension: str) -> list[str]:
    """What the artist sees in *sop* and the file will not hold. Refuses when the file would hold nothing."""
    if extension not in (".abc", ".fbx", ".obj"):
        return []

    geometry = sop.geometry()
    kinds = {prim.type() for prim in geometry.iterPrims()}
    if extension == ".fbx" and not kinds and geometry.iterPoints():
        raise _RefusedError("Un FBX ne garde pas de particules (points seuls) : choisis abc, usd ou bgeo.")
    if kinds & {hou.primType.VDB, hou.primType.Volume}:
        return [f"Un {extension} ne garde pas les volumes, ils sortent en polygones : choisis bgeo.sc ou usd."]
    return []


def _set_output(writer: _Writer, output: str) -> None:
    for name in (writer.parm, *_OUTPUT_PARMS):
        if name and writer.rop.parm(name) is not None:
            writer.rop.parm(name).set(output)
            return
    raise RuntimeError(f"Cannot set output parm on ROP type: {writer.rop.type().name()}")


def _set_options(rop: _Node, options: dict[str, object]) -> None:
    for name, value in options.items():
        parm = rop.parm(name)
        if parm is None:
            continue
        try:
            parm.set(value)
        except (hou.Error, TypeError) as exc:  # a value this ROP version does not take
            print(f"FLUX export: option {name}={value!r} skipped: {exc}")


def _cook(rop: _Node, node: _Node, frame_range: tuple[float, ...] | None) -> None:
    try:
        if hasattr(rop, "render"):
            if frame_range is None:
                rop.render()
            else:
                rop.render(frame_range=frame_range)
        else:
            _press_execute(rop, frame_range)
    except hou.Error as exc:
        raise RuntimeError(_cook_message(node, exc.instanceMessage())) from exc


def _press_execute(rop: _Node, frame_range: tuple[float, ...] | None) -> None:
    """A SOP ROP such as usdexport has no render()."""
    rop.parm("trange").set(0 if frame_range is None else 1)
    if frame_range is not None:
        frames = rop.parmTuple("f")
        frames.deleteAllKeyframes()
        frames.set((*frame_range, 1)[:3])
    rop.parm("execute").pressButton()


def _cook_message(node: _Node, message: str) -> str:
    """Houdini names the node that failed, often far upstream: say which node was exported and at which frame."""
    message = message.replace("The attempted operation failed.", "").strip()
    time = re.search(r"at time (-?[0-9]+(?:[.][0-9]+)?)", message)
    where = f" at frame {hou.timeToFrame(float(time.group(1))):g}" if time else ""
    return (
        f"Export of {node.path()} failed{where}. The error can come from any node it depends on "
        f"(inputs, object merges):\n{message}"
    )
