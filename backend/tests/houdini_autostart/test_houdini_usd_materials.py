"""A look republished from Houdini on its own asset holds its materials whole."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from dcc.houdini.houdini_usd_materials import complete_materials
from pxr import Sdf, Usd

ASSET = """#usda 1.0
def Xform "hero"
{
    def Scope "mtl"
    {
        def Material "skin"
        {
            token outputs:surface.connect = </hero/mtl/skin/surface.outputs:surface>
            def Shader "surface"
            {
                uniform token info:id = "UsdPreviewSurface"
                float inputs:roughness = 0.5
                token outputs:surface
            }
        }
        def Material "unused" { }
    }
    def Mesh "body" { }
}
"""

TWEAK = """#usda 1.0
over "hero"
{
    over "mtl"
    {
        over "skin"
        {
            over "surface"
            {
                float inputs:roughness = 0.1
            }
        }
    }
}
"""

ASSIGN = """#usda 1.0
over "hero"
{
    over "body"
    {
        rel material:binding = </hero/mtl/skin>
    }
}
"""


class CompleteMaterialsTest(unittest.TestCase):
    def complete(self, look):
        with tempfile.TemporaryDirectory() as folder:
            asset, file = Path(folder) / "asset.usda", Path(folder) / "look.usda"
            asset.write_text(ASSET, encoding="utf-8")
            file.write_text(look, encoding="utf-8")
            entry = Sdf.Layer.CreateAnonymous(".usda")
            entry.subLayerPaths = [file.as_posix(), asset.as_posix()]
            complete_materials(str(file), Usd.Stage.Open(entry))
            return Sdf.Layer.OpenAsAnonymous(str(file))

    def test_a_changed_or_an_assigned_material_is_written_whole(self):
        for look, roughness in ((TWEAK, 0.1), (ASSIGN, 0.5)):
            layer = self.complete(look)
            with self.subTest(roughness=roughness):
                self.assertEqual(layer.GetPrimAtPath("/hero/mtl").specifier, Sdf.SpecifierDef)
                self.assertEqual(layer.GetPrimAtPath("/hero").specifier, Sdf.SpecifierOver)
                self.assertEqual(layer.GetPrimAtPath("/hero/mtl/skin").typeName, "Material")
                self.assertEqual(layer.GetPrimAtPath("/hero/mtl/skin/surface").typeName, "Shader")
                value = layer.GetAttributeAtPath("/hero/mtl/skin/surface.inputs:roughness").default
                self.assertAlmostEqual(value, roughness)
                self.assertIsNone(layer.GetPrimAtPath("/hero/mtl/unused"))

    def test_a_material_defined_in_the_look_stays_as_it_is(self):
        look = ASSIGN.replace('over "body"', 'def Scope "mtl"\n{\ndef Material "skin"\n{\n}\n}\nover "body"')
        layer = self.complete(look)
        self.assertFalse(layer.GetPrimAtPath("/hero/mtl/skin").nameChildren)


if __name__ == "__main__":
    unittest.main()
