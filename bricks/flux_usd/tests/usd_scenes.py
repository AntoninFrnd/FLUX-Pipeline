"""Small USD exports written as text, shaped like what Maya and Houdini write."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_usd import DEPARTMENTS, Expected, check_file, clean_file
from pxr import Sdf

HEADER = """#usda 1.0
(
    defaultPrim = "{root}"
    metersPerUnit = 1
    upAxis = "Y"
    framesPerSecond = 25
    timeCodesPerSecond = 25
)
"""

# One character with everything in it, as a native export without any option writes it.
CHARACTER = (
    HEADER.format(root="hero")
    + """
def SkelRoot "hero" (
    kind = "assembly"
)
{
    double3 xformOp:translate.timeSamples = { 1: (0, 0, 0), 10: (5, 0, 0) }
    uniform token[] xformOpOrder = ["xformOp:translate"]

    def Xform "geo"
    {
        def Mesh "body" (
            prepend apiSchemas = ["SkelBindingAPI", "MaterialBindingAPI"]
        )
        {
            int[] faceVertexCounts = [3]
            int[] faceVertexIndices = [0, 1, 2]
            point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
            texCoord2f[] primvars:st = [(0, 0), (1, 0), (0, 1)] ( interpolation = "vertex" )
            int[] primvars:skel:jointIndices = [0, 0, 0] ( interpolation = "vertex"; elementSize = 1 )
            float[] primvars:skel:jointWeights = [1, 1, 1] ( interpolation = "vertex"; elementSize = 1 )
            uniform token[] skel:blendShapes = ["smile"]
            rel skel:blendShapeTargets = </hero/geo/body/smile>
            rel skel:skeleton = </hero/skel>
            rel material:binding = </mtl/skin>

            def BlendShape "smile"
            {
                uniform vector3f[] offsets = [(1, 0, 0)]
                uniform int[] pointIndices = [0]
            }
        }

        def Xform "door"
        {
            double xformOp:rotateY = 90
            uniform token[] xformOpOrder = ["xformOp:rotateY"]
        }

        def Mesh "cape"
        {
            int[] faceVertexCounts = [3]
            int[] faceVertexIndices = [0, 1, 2]
            point3f[] points.timeSamples = {
                1: [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                10: [(0, 0, 9), (1, 0, 9), (0, 1, 9)],
            }
        }
    }

    def Skeleton "skel" (
        prepend apiSchemas = ["SkelBindingAPI"]
    )
    {
        uniform token[] joints = ["root"]
        uniform matrix4d[] bindTransforms = [((1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,1))]
        uniform matrix4d[] restTransforms = [((1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,1))]
        rel skel:animationSource = </hero/skel/Animation>

        def SkelAnimation "Animation"
        {
            uniform token[] joints = ["root"]
            quatf[] rotations = [(1, 0, 0, 0)]
            half3[] scales = [(1, 1, 1)]
            float3[] translations.timeSamples = { 1: [(0, 0, 0)], 10: [(0, 7, 0)] }
        }
    }

    def Camera "rigCam"
    {
        float focalLength = 35
    }

    def Xform "lights"
    {
        def SphereLight "key"
        {
            double3 xformOp:translate = (1, 2, 3)
            uniform token[] xformOpOrder = ["xformOp:translate"]
        }
    }
}

def Scope "mtl"
{
    def Material "skin"
    {
        token outputs:surface.connect = </mtl/skin/preview.outputs:surface>

        def Shader "preview"
        {
            uniform token info:id = "UsdPreviewSurface"
            color3f inputs:diffuseColor.connect = </mtl/skin/color.outputs:rgb>
            token outputs:surface
        }

        def Shader "color"
        {
            uniform token info:id = "UsdUVTexture"
            asset inputs:file = @textures/skin.png@
            token inputs:sourceColorSpace = "sRGB"
            float3 outputs:rgb
        }
    }
}
"""
)

CAMERA = (
    HEADER.format(root="rig")
    + """
def Xform "rig" (
    kind = "assembly"
)
{
    double3 xformOp:translate.timeSamples = { 1: (0, 0, 20), 10: (0, 0, 25) }
    uniform token[] xformOpOrder = ["xformOp:translate"]

    def Camera "shotCam"
    {
        float focalLength.timeSamples = { 1: 35, 10: 50 }
    }

    def Mesh "previs"
    {
        point3f[] points = [(0, 0, 0)]
    }
}
"""
)

# Exported with the skin it grows on, and moving a little: the groomer left the timeline running.
GROOM = (
    HEADER.format(root="hero")
    + """
def Xform "hero"
{
    def Mesh "scalp"
    {
        point3f[] points = [(0, 0, 0)]
    }

    def Xform "groom"
    {
        double3 xformOp:translate = (0, 2, 0)
        uniform token[] xformOpOrder = ["xformOp:translate"]

        def BasisCurves "hair" (
            prepend apiSchemas = ["MaterialBindingAPI", "SkelBindingAPI"]
        )
        {
            uniform token type = "linear"
            int[] curveVertexCounts = [2, 2]
            point3f[] points.timeSamples = {
                1: [(0, 0, 0), (0, 1, 0), (1, 0, 0), (1, 1, 0)],
                2: [(0, 0, 0), (0, 3, 0), (1, 0, 0), (1, 3, 0)],
            }
            float[] widths = [0.01] (
                interpolation = "constant"
            )
            rel material:binding = </hero/red>
            rel skel:skeleton = </hero/skel>
            int[] primvars:skel:jointIndices = [0, 0, 0, 0] (
                elementSize = 1
                interpolation = "vertex"
            )
            float[] primvars:skel:jointWeights = [1, 1, 1, 1] (
                elementSize = 1
                interpolation = "vertex"
            )
        }
    }

    def Material "red"
    {
    }
}
"""
)


class UsdSceneTestCase(unittest.TestCase):
    """A temporary folder where a test writes exports and cleans them."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, text, name="export.usda"):
        file = self.folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        # USD wants a line end before a closing brace; the scenes stay shorter without it.
        file.write_text(text.replace(" }", "\n}"), encoding="utf-8")
        return file

    def clean(self, text, department, name="hero"):
        """The report of the cleaning of *text*, and the layer read again from the result."""
        result = self.folder / "publish" / f"{department}.usda"
        result.parent.mkdir(exist_ok=True)
        report = clean_file(self.write(text), result, DEPARTMENTS[department], name, 25)
        return report, Sdf.Layer.OpenAsAnonymous(str(result))

    def codes(self, file, department, name="hero", **expected):
        """The level and code of each problem of *file*."""
        findings = check_file(file, DEPARTMENTS[department], Expected(name, 25, **expected))
        return [(finding.level.value, finding.code) for finding in findings]


def prim_paths(layer):
    """Every prim of *layer* outside its variants, sorted."""
    paths = []
    layer.Traverse("/", lambda path: paths.append(str(path)) if path.IsPrimPath() else None)
    return sorted(paths)


def property_names(layer, prim):
    return sorted(layer.GetPrimAtPath(prim).properties.keys())
