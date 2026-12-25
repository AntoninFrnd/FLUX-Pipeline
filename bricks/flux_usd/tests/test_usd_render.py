"""How a shot is rendered: what each level changes, the layer written, and real images when husk is there."""

from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path

from flux_usd.core.assembly_plan import AssetCopy
from flux_usd.core.render_plan import (
    AOVS,
    Aov,
    RenderChanges,
    RenderPlan,
    merge_levels,
    read_render_changes,
    read_render_plan,
)
from flux_usd.core.shot_plan import ShotPlan
from flux_usd.services.assembly.render import RENDER_SETTINGS, build_render
from flux_usd.services.assembly.shot import build_shot
from pxr import Gf, Usd, UsdRender
from usd_scenes import HEADER, UsdSceneTestCase

KEY = {"source": "C.*<L.'key'>", "source_type": "lpe", "data_type": "color3f", "pixel_format": "color3h"}

BALL = HEADER.format(root="ball") + 'def Xform "ball" {\ndef Sphere "body" {\ndouble radius = 1\n}\n}\n'


def camera(*names):
    cameras = "\n".join(
        f'def Camera "{name}" {{\ndouble3 xformOp:translate = (0, 0, 8)\n'
        'uniform token[] xformOpOrder = ["xformOp:translate"]\n}'
        for name in names
    )
    return HEADER.format(root="cameras") + f'def Xform "cameras" {{\n{cameras}\n}}\n'


def light(color):
    return HEADER.format(root="lights") + (
        f'def Scope "lights" {{\ndef DomeLight "sky" {{\ncolor3f inputs:color = {color}\n'
        'string karma:light:lpetag = "key"\n}\n}\n'
    )


class LevelTests(unittest.TestCase):
    def merge(self, *documents):
        return merge_levels(map(read_render_changes, documents))

    def test_nothing_changed(self):
        choices = self.merge()
        self.assertEqual((choices.settings.resolution, choices.settings.engine), ((1920, 1080), "cpu"))
        self.assertEqual(choices.aovs, AOVS)

    def test_an_aov_of_the_project_reaches_a_shot_with_its_own_choices(self):
        shot = {"settings": {"samples": 16}, "aovs": {"cryptoObject": False}}
        before = self.merge({}, {}, shot)
        after = self.merge({"settings": {"resolution": [960, 540]}, "aovs": {"key": KEY}}, {}, shot)

        self.assertEqual(set(after.aovs) - set(before.aovs), {"key"})
        self.assertNotIn("cryptoObject", after.aovs)
        self.assertEqual((after.settings.resolution, after.settings.samples), ((960, 540), 16))

    def test_the_last_level_wins(self):
        choices = self.merge(
            {"settings": {"samples": 64}, "aovs": {"depth": False, "albedo": False}},
            {"settings": {"samples": 32}, "aovs": {"depth": True}},
            {"aovs": {"normal": {**KEY, "channel": "other"}}},
        )
        self.assertEqual(choices.settings.samples, 32)
        self.assertEqual(choices.aovs["depth"], AOVS["depth"])
        self.assertNotIn("albedo", choices.aovs)
        self.assertEqual(choices.aovs["normal"].channel, "other")

    def test_a_change_that_makes_no_sense_is_refused(self):
        refused = (
            {"settings": {"sampels": 4}},
            {"settings": {"samples": 0}},
            {"settings": {"samples": True}},
            {"settings": {"resolution": [1920]}},
            {"settings": {"resolution": 1920}},
            {"settings": {"engine": "arnold"}},
            {"settings": {"motion_blur": "no"}},
            {"settings": {"camera": "main"}},
            {"settings": {"overscan": 51}},
            {"settings": {"overscan": -1}},
            {"settings": {"overscan": True}},
            {"aovs": {"unknown": True}},
            {"aovs": {"key": {"source": "C"}}},
            {"aovs": {"key": {**KEY, "source_type": "light"}}},
            {"aovs": {"my key": KEY}},
            {"aovs": {"key": {**KEY, "channel": "N"}}},
            {"aovs": dict.fromkeys(AOVS, False)},
            {"aov": {}},
        )
        for document in refused:
            with self.subTest(document), self.assertRaises(ValueError):
                self.merge(document)

    def test_a_plan_with_an_unknown_key_is_refused(self):
        document = {"file_stem": "r", "shot": "shot.usda", "output": "r.exr"}
        self.assertEqual(read_render_plan(document, Path("here")).shot, Path("here/shot.usda"))
        for wrong in ({"file_stem": "r"}, {**document, "frames": 1}):
            with self.subTest(wrong), self.assertRaises(ValueError):
                read_render_plan(wrong, Path())


class RenderTestCase(UsdSceneTestCase):
    def build(self, *levels, output="$JOB/render/v001/sh0020.$F4.exr"):
        plan = RenderPlan("render", self.folder / "shot" / "sh0020.usda", output, levels)
        (self.folder / "render").mkdir(exist_ok=True)
        return build_render(plan, self.folder / "render")

    def write_shot(self, cameras, **layers):
        """The ball, lit and seen by *cameras*, assembled like any shot."""
        self.write(BALL, "ball.usda")
        files = {"camera": (self.write(cameras, "camera.usda"),), **layers}
        copies = (AssetCopy("ball01", "prop", self.folder / "ball.usda"),)
        (self.folder / "shot").mkdir(exist_ok=True)
        plan = ShotPlan("sh0020", 25, (1, 10), copies=copies, layers=files)
        self.assertEqual(build_shot(plan, self.folder / "shot").findings, [])
        return self.folder / "shot" / "sh0020.usda"


class RenderLayerTests(RenderTestCase):
    def test_the_layer_is_standard_usd(self):
        self.write_shot(camera("main"))
        changes = RenderChanges({"resolution": (64, 36), "engine": "xpu", "motion_blur": False}, {"key": Aov(**KEY)})
        report = self.build(changes)
        self.assertEqual(report.findings, [])

        stage = Usd.Stage.Open(report.files[0])
        settings = UsdRender.Settings(stage.GetPrimAtPath(RENDER_SETTINGS))
        self.assertEqual(settings.GetResolutionAttr().Get(), Gf.Vec2i(64, 36))
        self.assertEqual([str(path) for path in settings.GetCameraRel().GetTargets()], ["/cameras/main"])
        self.assertTrue(settings.GetDisableMotionBlurAttr().Get())
        self.assertEqual(settings.GetDataWindowNDCAttr().Get(), Gf.Vec4f(0, 0, 1, 1))
        self.assertEqual(settings.GetPrim().GetAttribute("husk:default_delegate").Get(), "BRAY_HdKarmaXPU")

        product = UsdRender.Product(stage.GetPrimAtPath(settings.GetProductsRel().GetTargets()[0]))
        self.assertEqual(product.GetProductNameAttr().Get(), "$JOB/render/v001/sh0020.$F4.exr")
        names = [path.name for path in product.GetOrderedVarsRel().GetTargets()]
        self.assertEqual(names, [*AOVS, "key"])
        key = UsdRender.Var(stage.GetPrimAtPath("/Render/Vars/key"))
        self.assertEqual((key.GetSourceNameAttr().Get(), key.GetSourceTypeAttr().Get()), ("C.*<L.'key'>", "lpe"))

    def test_the_camera_is_the_one_of_the_shot(self):
        self.write_shot(camera("left", "right"))
        report = self.build()
        self.assertEqual(
            [(found.code, found.where) for found in report.findings], [("severalCameras", "/cameras/left")]
        )
        self.assertEqual(self.build(RenderChanges({"camera": "/cameras/right"})).findings, [])

        lost = self.build(RenderChanges({"camera": "/cameras/gone"}))
        self.assertEqual((lost.files, lost.findings[0].code), ([], "noCamera"))

    def test_nothing_is_written_without_a_shot_or_a_camera(self):
        self.assertEqual((self.build().files, self.build().findings[0].code), ([], "missingFile"))
        self.write_shot(HEADER.format(root="cameras") + 'def Xform "cameras" {\n}\n')
        self.assertEqual((self.build().files, self.build().findings[0].code), ([], "noCamera"))


@unittest.skipUnless("HFS" in os.environ, "husk comes with Houdini: run in hython")
class HuskTests(RenderTestCase):
    """Real images, by Karma on the processor."""

    def render(self, shot):
        environment = {**os.environ, "JOB": self.folder.as_posix()}
        husk = Path(os.environ["HFS"]) / "bin" / "husk"
        command = [str(husk), "--settings", RENDER_SETTINGS, "--make-output-path", "-f", "1", "-n", "1", str(shot)]
        # From another folder than the one of the shot: a farm starts anywhere.
        done = subprocess.run(command, env=environment, cwd=Path.home(), capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return self.read_image(self.folder / "render" / "v001" / "sh0020.0001.exr")

    def read_image(self, file):
        """The size of the image, and the mean of the channels of each AOV."""
        import OpenImageIO  # noqa: PLC0415  comes with Houdini

        means = {}
        first = OpenImageIO.ImageBuf(str(file), 0, 0)
        for part in range(first.nsubimages):
            image = OpenImageIO.ImageBuf(str(file), part, 0)
            means[image.spec().getattribute("name")] = OpenImageIO.ImageBufAlgo.computePixelStats(image).avg
        return (first.spec().width, first.spec().height), means

    def test_a_new_light_changes_the_image_without_a_rebuild(self):
        light_file = self.write(light("(1, 0, 0)"), "light.usda")
        render_file = self.folder / "render" / "render.usda"
        self.write_shot(camera("main"), lighting=(light_file,))
        changes = RenderChanges({"resolution": (64, 36), "samples": 4, "overscan": 25}, {"key": Aov(**KEY)})
        self.assertEqual(self.build(changes).files, [str(render_file)])
        shot = self.write_shot(camera("main"), lighting=(light_file,), render=(render_file,))

        size, red = self.render(shot)
        # A quarter more on each side.
        self.assertEqual(size, (96, 54))
        self.assertTrue({"C", "albedo", "N", "depth", "key", "cryptoObject00", "cryptoMaterial00"} <= set(red), red)
        self.assertGreater(red["C"][0], 0.01)
        self.assertGreater(red["key"][0], 0.01)

        self.write(light("(0, 0, 1)"), "light.usda")
        blue = self.render(shot)[1]
        self.assertGreater(red["C"][0], red["C"][2] * 5)
        self.assertGreater(blue["C"][2], blue["C"][0] * 5)


if __name__ == "__main__":
    unittest.main()
