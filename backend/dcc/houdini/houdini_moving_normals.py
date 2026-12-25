"""Find the parts of a Houdini cache whose points move while their normals stay behind, and compute those again.

A Point Deform on a mesh with vertex normals leaves the normals of the rest pose. Published as they are, the shot is
lit with them. Only the parts at fault are touched: the others keep the normals the artist gave them.
"""

# hou ships no type stubs.
# pyright: reportMissingImports=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportUnknownParameterType=false

from __future__ import annotations

from typing import Any

import hou

# numpy comes with Houdini.
import numpy as np

# hou ships no type stubs.
_Node = Any

# Under this share of the size of a part, a change of shape is rounding.
_SAME_SHAPE = 1e-3

# What is read of each vertex; the part is the number of the first primitive that has the same name.
_MEASURE = """
v@flux_point = point(0, "P", @ptnum);
v@flux_normal = hasvertexattrib(0, "N") ? vertex(0, "N", @vtxnum) : point(0, "N", @ptnum);
i@flux_part = {part};
"""


def with_moving_normals(geometry: _Node, frame_range: tuple[float, float]) -> _Node:
    """*geometry*, or a node after it where the normals left behind are computed again."""
    if not geometry.isTimeDependent():
        return geometry

    found = geometry.geometry()
    on_vertices = found.findVertexAttrib("N") is not None
    on_points = not on_vertices and found.findPointAttrib("N") is not None
    if on_vertices or on_points:
        group = _group_left_behind(geometry, frame_range)
    else:
        # Without normals the shot would show those of the model, at rest. New ones would be zeros on the curves.
        group = "" if found.globPrims("@intrinsic:closed=0") else "*"
    if not group:
        return geometry

    normals = geometry.parent().createNode("normal")
    normals.setInput(0, geometry)
    normals.parm("group").set(group)
    normals.parm("grouptype").set("prims")
    normals.parm("type").set("typepoint" if on_points else "typevertex")
    return normals


def _group_left_behind(geometry: _Node, frame_range: tuple[float, float]) -> str:
    """The primitives to compute again, as a Houdini group; empty when there are none."""
    named_by = next((name for name in ("path", "name") if geometry.geometry().findPrimAttrib(name)), None)
    measure = geometry.parent().createNode("attribwrangle")
    measure.setInput(0, geometry)
    measure.parm("class").set("vertex")
    part = f'findattribval(0, "prim", "{named_by}", string(prim(0, "{named_by}", @primnum)))' if named_by else "0"
    measure.parm("snippet").set(_MEASURE.format(part=part))

    start, end = frame_range
    # The middle too: a cycle ends where it starts.
    moments = [measure.geometryAtFrame(frame) for frame in (start, (start + end) // 2, end)]
    parts = np.array(moments[0].vertexIntAttribValues("flux_part"))
    points = [_vectors(moment, "flux_point") for moment in moments]
    normals = [_vectors(moment, "flux_normal") for moment in moments]
    if len({len(moment) for moment in points}) > 1:
        # A simulated mesh that changes makes its own normals.
        return ""

    first_prims = [moments[0].prim(number) for number in parts_left_behind(parts, points, normals)]
    polygons = [prim for prim in first_prims if prim.type() == hou.primType.Polygon and prim.isClosed()]
    if named_by is None:
        return "*" if polygons else ""
    return " ".join(f'@{named_by}="{prim.stringAttribValue(named_by)}"' for prim in polygons)


def _vectors(geometry: hou.Geometry, name: str) -> np.ndarray:
    return np.frombuffer(geometry.vertexFloatAttribValuesAsString(name), np.float32).reshape(-1, 3)


def parts_left_behind(parts: np.ndarray, points: list[np.ndarray], normals: list[np.ndarray]) -> list[int]:
    """The parts that turn or deform between the moments while none of their normals changes.

    *parts* gives the part of each vertex; *points* and *normals* hold one array of vertices per moment. A part that
    only slides keeps its normals: they are still right.
    """
    names, first, part_of = np.unique(parts, return_index=True, return_inverse=True)

    def shape(moment: np.ndarray) -> np.ndarray:
        return moment - moment[first][part_of]

    def total(per_vertex: np.ndarray) -> np.ndarray:
        return np.bincount(part_of, weights=per_vertex, minlength=len(names))

    rest = shape(points[0])
    size = total((rest**2).sum(axis=1))
    left_behind = np.zeros(len(names), dtype=bool)
    for moment in points[1:]:
        change = total(((shape(moment) - rest) ** 2).sum(axis=1))
        left_behind |= change > size * _SAME_SHAPE**2
    for moment in normals[1:]:
        left_behind &= total((moment != normals[0]).any(axis=1)) == 0
    return [int(name) for name in names[left_behind]]
