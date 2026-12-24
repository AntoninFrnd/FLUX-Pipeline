"""Each check stays silent on a clean file and speaks on a bad one."""

from __future__ import annotations

import unittest

from flux_usd import DEPARTMENTS
from usd_scenes import CAMERA, CHARACTER, GROOM, HEADER, UsdSceneTestCase

BLOCKING = "blocking"
WARNING = "warning"


class CheckTests(UsdSceneTestCase):
    def setUp(self):
        super().setUp()
        self.write("", "textures/skin.png")

    def cleaned(self, department, name="hero"):
        """The text of a good file of *department*."""
        export = {"camera": CAMERA, "groom": GROOM}.get(department, CHARACTER)
        _, layer = self.clean(export, department, name)
        return layer.ExportToString().replace("@../textures", "@./textures")

    def broken(self, department, old, new, **expected):
        """The problems of a good file where *old* became *new*."""
        text = self.cleaned(department)
        self.assertIn(old, text)
        return self.codes(self.write(text.replace(old, new), "bad.usda"), department, **expected)

    def test_clean_files_have_no_problem(self):
        for department in DEPARTMENTS:
            with self.subTest(department=department):
                file = self.write(self.cleaned(department), "good.usda")
                self.assertEqual(self.codes(file, department, frame_range=(1, 10)), [])

    def test_unreadable(self):
        self.assertEqual(self.codes(self.write("not usd"), "model"), [(BLOCKING, "unreadable")])
        self.assertEqual(self.codes(self.folder / "absent.usda", "model"), [(BLOCKING, "unreadable")])

    def test_fps(self):
        self.assertEqual(self.broken("anim", "PerSecond = 25", "PerSecond = 24"), [(BLOCKING, "fps")])

    def test_no_written_fps_is_24(self):
        text = self.cleaned("anim").replace("framesPerSecond = 25", "").replace("timeCodesPerSecond = 25", "")
        self.assertEqual(self.codes(self.write(text), "anim"), [(BLOCKING, "fps")])

    def test_colour_space(self):
        line = 'token inputs:sourceColorSpace = "sRGB"'
        self.assertEqual(self.broken("look", line, ""), [(BLOCKING, "colorSpace")])
        self.assertEqual(self.broken("look", line, line.replace("sRGB", "auto")), [(BLOCKING, "colorSpace")])

    def test_colour_space_of_a_texture_set_on_the_material(self):
        def texture(metadata):
            return self.broken(
                "look",
                'def Shader "color"',
                f"asset inputs:map = @./textures/skin.png@ {metadata}\n"
                'def Shader "image" { asset inputs:file.connect = </hero/mtl/skin.inputs:map> }\n def Shader "color"',
            )

        self.assertEqual(texture(""), [(BLOCKING, "colorSpace")])
        self.assertEqual(texture('( colorSpace = "sRGB" )'), [])

    def test_root(self):
        self.assertEqual(
            self.broken(
                "model",
                "def Xform",
                'def Xform "junk" {}\ndef Xform',
            )[0],
            (WARNING, "root"),
        )
        self.assertEqual(self.broken("model", 'defaultPrim = "hero"', ""), [(WARNING, "defaultPrim")])
        self.assertEqual(self.broken("model", 'kind = "component"', ""), [(WARNING, "kind")])
        self.assertEqual(self.broken("rig", "def SkelRoot", "def Xform"), [(WARNING, "rootType")])
        self.assertEqual(self.broken("look", 'def "hero"', 'def Xform "hero"'), [(WARNING, "rootType")])

    def test_units(self):
        self.assertEqual(
            self.broken("model", "metersPerUnit = 1", "metersPerUnit = 0.01"), [(WARNING, "metersPerUnit")]
        )
        self.assertEqual(self.broken("model", 'upAxis = "Y"', 'upAxis = "Z"'), [(WARNING, "upAxis")])

    def test_metadata_lost_under_another_file(self):
        new = 'upAxis = "Y"\n    expressionVariables = { string A = "b" }'
        self.assertEqual(self.broken("model", 'upAxis = "Y"', new), [(WARNING, "rootOnlyMetadata")])

    def test_external_files(self):
        self.assertEqual(self.broken("look", "skin.png", "absent.png"), [(WARNING, "missingFile")])
        absolute = (self.folder / "textures" / "skin.png").as_posix()
        self.assertEqual(self.broken("look", "./textures/skin.png", absolute), [(WARNING, "absolutePath")])

        self.write(self.cleaned("model"), "other.usda")
        new = 'kind = "component"\n prepend references = @./other.usda@'
        self.assertEqual(self.broken("model", 'kind = "component"', new), [(WARNING, "otherUsd")])

    def test_foreign_content(self):
        file = self.write(CHARACTER)
        found = self.codes(file, "model")
        self.assertIn((WARNING, "foreignContent"), found)

        extra = 'def Camera "a" {}\n def Camera "b" {}\n def Xform "geo"'
        self.assertEqual(self.broken("model", 'def Xform "geo"', extra), [(WARNING, "foreignContent")])

    def test_empty(self):
        for department in ("model", "look", "rig", "anim", "camera"):
            with self.subTest(department=department):
                file = self.write(HEADER.format(root="hero") + 'def Xform "hero" {}\n')
                self.assertIn((WARNING, "empty"), self.codes(file, department))

    def test_model(self):
        new = 'def Mesh "cape"\n{\n token visibility = "invisible"\n'
        self.assertEqual(self.broken("model", 'def Mesh "cape"\n        {\n', new), [(WARNING, "hidden")])

    def test_look(self):
        line = "token outputs:surface.connect = </hero/mtl/skin/preview.outputs:surface>"
        self.assertEqual(self.broken("look", line, "token outputs:surface"), [(WARNING, "noSurface")])
        new = "rel material:binding = </hero/mtl/gone>"
        self.assertEqual(
            self.broken("look", "rel material:binding = </hero/mtl/skin>", new), [(WARNING, "missingMaterial")]
        )

    def test_rig(self):
        self.assertEqual(self.broken("rig", "rel skel:skeleton = </hero/skel>", ""), [(WARNING, "noSkeleton")])
        self.assertEqual(self.broken("rig", "primvars:skel:jointWeights", "primvars:skel:other"), [(WARNING, "noSkin")])

    def test_anim(self):
        line = "rel skel:animationSource = </hero/skel/Animation>"
        self.assertEqual(self.broken("anim", line, ""), [(WARNING, "unusedAnimation")])
        file = self.write(self.cleaned("anim"), "short.usda")
        self.assertEqual(self.codes(file, "anim", frame_range=(1, 18)), [(WARNING, "frameRange")])

    def test_camera(self):
        two = self.broken("camera", 'def Camera "shotCam"', 'def Camera "old" {}\n def Camera "shotCam"')
        self.assertEqual(two, [(WARNING, "severalCameras")])

    def test_blocking_comes_first(self):
        found = self.broken("anim", "timeCodesPerSecond = 25", "timeCodesPerSecond = 24", frame_range=(1, 99))
        self.assertEqual(found, [(BLOCKING, "fps"), (WARNING, "frameRange")])


if __name__ == "__main__":
    unittest.main()
