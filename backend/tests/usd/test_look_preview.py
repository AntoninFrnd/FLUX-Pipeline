"""What the 3D view changes in the materials: a preview for RenderMan ones, no MaterialX over an own preview."""

import tempfile
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from pxr import Sdf, Usd, UsdShade

_FILE = Path(__file__).resolve().parents[2] / "resources" / "usdview" / "look_preview.py"
_spec = spec_from_file_location("look_preview", _FILE)
assert _spec
assert _spec.loader
look_preview = module_from_spec(_spec)
_spec.loader.exec_module(look_preview)


class LookPreviewTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.stage = Usd.Stage.CreateInMemory()
        self.material = UsdShade.Material.Define(self.stage, "/looks/skin")
        self.surface = UsdShade.Shader.Define(self.stage, "/looks/skin/surface")
        self.surface.CreateIdAttr("PxrSurface")
        self.surface.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set((1, 0, 0))
        output = self.surface.CreateOutput("bxdf_out", Sdf.ValueTypeNames.Token)
        self.material.CreateSurfaceOutput("ri").ConnectToSource(output)

    def _preview(self) -> UsdShade.Shader:
        self.assertEqual(look_preview.preview_looks(self.stage), 1)
        return self.material.ComputeSurfaceSource()[0]

    def test_the_colour_is_shown_and_the_file_untouched(self) -> None:
        before = self.stage.GetRootLayer().ExportToString()
        preview = self._preview()
        self.assertEqual(preview.GetIdAttr().Get(), "UsdPreviewSurface")
        self.assertEqual(tuple(preview.GetInput("diffuseColor").Get()), (1, 0, 0))
        self.assertEqual(self.stage.GetRootLayer().ExportToString(), before)

    def test_the_image_beside_the_tex_is_read(self) -> None:
        (self.folder / "skin.1001.png").touch()
        texture = UsdShade.Shader.Define(self.stage, "/looks/skin/texture")
        tex = f"{self.folder.as_posix()}/skin._MAPID_.png.tex"
        texture.CreateInput("filename", Sdf.ValueTypeNames.String).Set(tex)
        color = texture.CreateOutput("resultRGB", Sdf.ValueTypeNames.Color3f)
        self.surface.GetInput("diffuseColor").ConnectToSource(color)
        source = self._preview().GetInput("diffuseColor").GetConnectedSources()[0][0].source
        file = UsdShade.Shader(source.GetPrim()).GetInput("file").Get().path
        self.assertTrue(file.endswith("skin.<UDIM>.png"), file)

    def test_a_material_with_its_own_preview_is_left_alone(self) -> None:
        own = UsdShade.Shader.Define(self.stage, "/looks/skin/own")
        self.material.CreateSurfaceOutput().ConnectToSource(own.CreateOutput("surface", Sdf.ValueTypeNames.Token))
        self.assertEqual(look_preview.preview_looks(self.stage), 0)

    def test_an_own_preview_is_drawn_rather_than_the_materialx(self) -> None:
        own = UsdShade.Shader.Define(self.stage, "/looks/skin/own")
        own.CreateIdAttr("UsdPreviewSurface")
        self.material.CreateSurfaceOutput().ConnectToSource(own.CreateOutput("surface", Sdf.ValueTypeNames.Token))
        shader = UsdShade.Shader.Define(self.stage, "/looks/skin/mtlx")
        out = shader.CreateOutput("out", Sdf.ValueTypeNames.Token)
        self.material.CreateSurfaceOutput("mtlx").ConnectToSource(out)
        self.material.CreateDisplacementOutput("mtlx").ConnectToSource(out)
        before = self.stage.GetRootLayer().ExportToString()

        self.assertEqual(look_preview.preview_looks(self.stage), 1)

        self.assertFalse(self.material.GetSurfaceOutput("mtlx").HasConnectedSource())
        self.assertFalse(self.material.GetDisplacementOutput("mtlx").HasConnectedSource())
        self.assertTrue(self.material.GetSurfaceOutput().HasConnectedSource())
        self.assertEqual(self.stage.GetRootLayer().ExportToString(), before)


if __name__ == "__main__":
    unittest.main()
