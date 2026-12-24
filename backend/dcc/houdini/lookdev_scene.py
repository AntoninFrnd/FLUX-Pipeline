"""The scene to try a look in: the assembled USD, a camera that frames it, and lights.

The code runs inside Houdini, on native nodes only, so the scene opens on a machine without FLUX.
"""

from __future__ import annotations

from dcc.houdini.project_root import PROJECT_ROOT_CODE

_BUILD_SCENE = """
import math
from pxr import Usd, UsdGeom


def frame_of(stage):
    # Center and radius of everything there is to see, on the current frame.
    purposes = [UsdGeom.Tokens.default_, UsdGeom.Tokens.render]
    box = UsdGeom.BBoxCache(Usd.TimeCode(hou.frame()), purposes).ComputeWorldBound(stage.GetPseudoRoot())
    bounds = box.ComputeAlignedRange()
    if bounds.IsEmpty():
        return (0.0, 0.0, 0.0), 1.0
    return tuple(bounds.GetMidpoint()), bounds.GetSize().GetLength() / 2 or 1.0


def look_through(camera, center, radius):
    # Far enough for the whole sphere to fit in the height of a 16:9 image.
    height = camera.evalParm("horizontalAperture") * 9 / 16
    half_angle = math.atan(height / 2 / camera.evalParm("focalLength"))
    distance = radius / math.sin(half_angle)
    camera.parmTuple("t").set((center[0], center[1], center[2] + distance))
    camera.parmTuple("clippingRange").set((distance / 1000, distance + radius * 100))


stage = hou.node("/stage")
subject = stage.createNode("sublayer", "subject")
subject.parm("filepath1").set(SUBJECT)
flux_store_file(subject, SUBJECT)
center, radius = frame_of(subject.stage())

camera = subject.createOutputNode("camera", "camera")
camera.parm("primpath").set("/lookdev/camera")
look_through(camera, center, radius)

key = camera.createOutputNode("distantlight", "key")
key.parm("primpath").set("/lookdev/key")
key.parmTuple("r").set((-35, 40, 0))

dome = key.createOutputNode("domelight", "dome")
dome.parm("primpath").set("/lookdev/dome")
dome.parm("xn__inputsintensity_i0a").set(0.3)

stage.layoutChildren()
dome.setDisplayFlag(True)
"""


def lookdev_code(subject: str) -> str:
    """Script that builds the scene in /stage around the USD file *subject*."""
    return f"import hou\nSUBJECT = {subject!r}\n{PROJECT_ROOT_CODE}\n{_BUILD_SCENE}"
