"""Caches in one file per image, read by the shot as value clips."""

from __future__ import annotations

import unittest

from flux_usd import DEPARTMENTS, AssetCopy, Element, clean_file
from pxr import Sdf, Usd, UsdGeom
from test_usd_shot import HERO, ShotTestCase
from usd_scenes import HEADER

SMOKE = "/assets/fx/smoke01"

IMAGE = (
    HEADER.format(root="smoke")
    + """
def Xform "smoke"
{{
    def Mesh "core"
    {{
        int[] faceVertexCounts.timeSamples = {{
            {image}: [{count}],
        }}
        point3f[] points.timeSamples = {{
            {image}: [{points}],
        }}
        color3f[] primvars:displayColor = [(1, 0, 0)]
    }}

    def Volume "cloud"
    {{
        rel field:density = </smoke/cloud/density>

        def OpenVDBAsset "density"
        {{
            asset filePath.timeSamples = {{
                {image}: @./smoke.{image}.vdb@,
            }}
        }}
    }}
}}
"""
)

HERO_IMAGE = (
    HEADER.format(root="hero")
    + """
def Xform "hero"
{{
    def Xform "geo"
    {{
        def Mesh "body"
        {{
            point3f[] points.timeSamples = {{
                {image}: [({x}, 0, 0)],
            }}
        }}
    }}
}}
"""
)


class SequenceTestCase(ShotTestCase):
    def publish_images(self, numbers=range(1, 11), text=None):
        """One cleaned file per image, with one more point in each; returns the element of the shot."""
        frames = self.folder / "fx/smoke01/v001/frames"
        frames.mkdir(parents=True, exist_ok=True)
        for image in numbers:
            points = ", ".join(f"({image}, {index}, 0)" for index in range(image))
            export = self.write((text or IMAGE).format(image=image, count=image, points=points))
            (export.parent / f"smoke.{image}.vdb").touch()
            (frames / f"smoke.{image}.vdb").touch()
            clean_file(export, frames / f"smoke01.{image:04}.usd", DEPARTMENTS["fx"], SMOKE, 25)
        return Element(SMOKE, frames / "smoke01.####.usd")

    def hero_images(self, department, x):
        """The body of the hero, one file per image, its point at *x* plus the image."""
        folder = self.folder / department
        folder.mkdir()
        for image in range(1, 11):
            export = self.write(HERO_IMAGE.format(image=image, x=x + image))
            clean_file(export, folder / f"hero01.{image:04}.usd", DEPARTMENTS["cfx"], HERO, 25)
        return Element(HERO, folder / "hero01.####.usd")


class PlayTests(SequenceTestCase):
    def test_each_image_shows_its_own_values(self):
        shot = self.open(elements={"fx": (self.publish_images(),)})
        core = UsdGeom.Mesh(shot.GetPrimAtPath(f"{SMOKE}/core"))
        for image in (2, 9):
            points = core.GetPointsAttr().Get(image)
            self.assertEqual((len(points), tuple(points[0])), (image, (image, 0, 0)))
            self.assertEqual(list(core.GetFaceVertexCountsAttr().Get(image)), [image])
            volume = shot.GetAttributeAtPath(f"{SMOKE}/cloud/density.filePath").Get(image)
            self.assertTrue(volume.resolvedPath.endswith(f"smoke.{image}.vdb"), volume)
        self.assertEqual(tuple(core.GetDisplayColorAttr().Get(5)[0]), (1, 0, 0))
        self.assertTrue(shot.GetPrimAtPath(SMOKE).IsModel())

    def test_two_small_files_beside_the_shot_and_relative_paths(self):
        report = self.build(elements={"fx": (self.publish_images(),)})
        names = ["", "_casting", "_fx", "_fx_smoke01_topology", "_fx_smoke01_manifest"]
        self.assertEqual(report.files, [str(self.built / f"proj_sh0020{name}.usda") for name in names])
        layer = Sdf.Layer.OpenAsAnonymous(str(self.built / "proj_sh0020_fx.usda"))
        self.assertEqual(list(layer.subLayerPaths), ["./proj_sh0020_fx_smoke01_topology.usda"])
        clips = layer.GetPrimAtPath(SMOKE).GetInfo("clips")["fx_smoke01"]
        self.assertEqual(clips["assetPaths"][0].path, "../fx/smoke01/v001/frames/smoke01.0001.usd")
        self.assertEqual(clips["manifestAssetPath"].path, "./proj_sh0020_fx_smoke01_manifest.usda")
        self.assertLess(sum(path.stat().st_size for path in self.built.iterdir()), 10_000)

    def test_simulation_in_images_wins_over_the_animation(self):
        hero = AssetCopy("hero01", "char", self.publish("hero", root_type="SkelRoot"))
        # The animation in one file, then in images too.
        animations = (self.animation("hero01", "v001", 50, 59), self.hero_images("animation", 200))
        cloth = self.hero_images("cloth", 100)
        for animation in animations:
            with self.subTest(animation.file.name):
                report = self.build(copies=(hero,), elements={"animation": (animation,), "simulation": (cloth,)})
                stage = Usd.Stage.Open(report.files[0])
                # Built twice at the same place: USD may still know the first one.
                stage.Reload()
                points = stage.GetAttributeAtPath(f"{HERO}/geo/body.points")
                self.assertEqual([tuple(points.Get(image)[0]) for image in (2, 9)], [(102, 0, 0), (109, 0, 0)])

    def test_two_sequences_on_one_element(self):
        smoke = self.publish_images()
        twin = self.folder / "fx/twin"
        twin.mkdir()
        for image in range(1, 11):
            heat = f"custom int heat.timeSamples = {{ {image}: {image} }}"
            text = f'over "assets" {{ over "fx" {{ over "smoke01" {{ {heat} }} }} }}'
            self.layer(f"fx/twin/heat.{image}.usda", text)
        shot = self.open(elements={"fx": (smoke, Element(SMOKE, twin / "heat.#.usda"))})
        self.assertEqual([shot.GetAttributeAtPath(f"{SMOKE}.heat").Get(image) for image in (2, 9)], [2, 9])
        self.assertEqual(len(shot.GetAttributeAtPath(f"{SMOKE}/core.points").Get(9)), 9)


class ProblemTests(SequenceTestCase):
    def codes(self, element):
        return self.codes_of(self.build(elements={"fx": (element,)}))

    def test_waits_for_a_missing_image(self):
        element = self.publish_images([1, 2, 3, 5, 6, 9, 10])
        report = self.build(elements={"fx": (element,)})
        self.assert_waits(report, "missingImage", self.built)
        self.assertIn("no image 4 and 2 more", report.findings[0].message)

    def test_waits_when_no_image_exists(self):
        element = Element(SMOKE, self.folder / "nowhere/smoke.####.usd")
        self.assert_waits(self.build(elements={"fx": (element,)}), "missingFile", self.built)

    def test_waits_for_an_image_that_cannot_be_read(self):
        element = self.publish_images()
        element.file.with_name("smoke01.0010.usd").write_text("not usd", encoding="utf-8")
        self.assert_waits(self.build(elements={"fx": (element,)}), "unreadable", self.built)

    def test_waits_for_images_of_another_element(self):
        element = Element("/assets/fx/fire01", self.publish_images().file)
        self.assert_waits(self.build(elements={"fx": (element,)}), "misplaced", self.built)

    def test_warns_when_the_images_do_not_cover_the_shot(self):
        self.assertEqual(self.codes(self.publish_images(range(1, 9))), [("warning", "frameRange")])

    def test_warns_when_prims_come_and_go(self):
        element = self.publish_images()
        self.publish_images([10], IMAGE.replace('Mesh "core"', 'Mesh "debris"'))
        self.assertEqual(self.codes(element), [("warning", "changingPrims")])

    def test_warns_when_nothing_has_a_time(self):
        still = (
            HEADER.format(root="smoke") + 'def Xform "smoke" {{ def Mesh "core" {{ point3f[] points = [{points}] }} }}'
        )
        self.assertEqual(self.codes(self.publish_images(text=still)), [("warning", "stillImages")])


if __name__ == "__main__":
    unittest.main()
