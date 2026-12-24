"""Does the work of a shot go with the hero it casts: the LOD of a point cache."""

from __future__ import annotations

import unittest
from dataclasses import replace

from flux_usd import DEPARTMENTS, AssetCopy, Element, ShotPlan, build_shot, clean_file
from pxr import Usd, UsdGeom
from test_usd_component import GROOM, ComponentTestCase
from usd_scenes import HEADER

HERO = "/assets/char/hero01"

PICK_LOD = """#usda 1.0
over "assets" {{ over "char" {{ over "hero01" (
    variants = {{
        string lod = "{lod}"
    }}
) {{ }} }} }}
"""

CACHE = (
    HEADER.format(root="hero")
    + """
def Xform "hero"
{{
    def Xform "geo"
    {{
        def Mesh "body"
        {{
            point3f[] points.timeSamples = {{
                1: {first},
                10: {last},
            }}
        }}
    }}
}}
"""
)

HAIR_CACHE = (
    HEADER.format(root="hero")
    + """
def Xform "hero"
{
    def BasisCurves "hair"
    {
        point3f[] points.timeSamples = {
            1: [(0, 0, 0), (0, 1, 0)],
            10: [(0, 0, 0), (0, 9, 0)],
        }
    }
}
"""
)


class ShotOfAHeroTestCase(ComponentTestCase):
    """The hero of the component tests, cast in a shot."""

    def setUp(self):
        super().setUp()
        self.plan = self.publish_hero()

    def cleaned(self, export, department, lod=""):
        result = self.folder / f"{department}.usda"
        clean_file(self.write(export), result, DEPARTMENTS[department], HERO, 25, lod)
        return Element(HERO, result)

    def shoot(self, layers=None, **elements):
        """The problems of the shot, and its stage."""
        self.assertEqual(self.build(self.plan)[1], [])
        copy = AssetCopy("hero01", "char", self.component / "hero_component.usda")
        plan = ShotPlan("sh", 25, (1, 10), copies=(copy,), layers=layers or {}, elements=elements)
        report = build_shot(plan, self.folder / "shot")
        stage = Usd.Stage.Open(report.files[0])
        return [(finding.code, finding.where) for finding in report.findings], stage


class CachedLodTests(ShotOfAHeroTestCase):
    def cache(self, count, lod=""):
        """The body with *count* points, at 1 then at 10 on the first frame and the last one."""
        first, last = ([(frame, index, 0) for index in range(count)] for frame in (1, 10))
        return self.cleaned(CACHE.format(first=first, last=last), "cfx", lod)

    def pick(self, lod, department="layout"):
        return {department: (self.write(PICK_LOD.format(lod=lod), f"{department}.usda"),)}

    def body(self, stage):
        """The number of points and of face corners of the body at two frames, with its first point."""
        mesh = UsdGeom.Mesh(stage.GetPrimAtPath(f"{HERO}/geo/body"))
        shown = []
        for frame in (1, 10):
            points = mesh.GetPointsAttr().Get(frame)
            shown.append((len(points), sum(mesh.GetFaceVertexCountsAttr().Get(frame)), tuple(points[0])))
        return shown

    def test_cache_shows_the_lod_it_was_made_on(self):
        problems, stage = self.shoot(self.pick("low"), simulation=(self.cache(6, "high"),))
        self.assertEqual(problems, [])
        self.assertEqual(self.body(stage), [(6, 6, (1, 0, 0)), (6, 6, (10, 0, 0))])

    def test_cache_that_does_not_say_its_lod(self):
        cache = self.cache(6)
        problems, stage = self.shoot(self.pick("low"), simulation=(cache,))
        self.assertEqual(problems, [("cacheLod", str(cache.file))])
        # What the finding is about: six points on the faces of the low mesh.
        self.assertEqual(self.body(stage)[0][:2], (6, 4))

    def test_lod_forced_above_the_cache(self):
        cache = self.cache(6, "high")
        problems, _ = self.shoot(self.pick("low", "overrides"), simulation=(cache,))
        self.assertEqual(problems, [("cacheLod", str(cache.file))])

    def test_groom_cache_fits_every_lod(self):
        made_on = {"geometry": self.version("model")}
        groom = self.publish("groom", GROOM)
        self.plan = replace(self.plan, groom=groom, made_on={**self.plan.made_on, "groom": made_on})
        problems, stage = self.shoot(self.pick("low"), simulation=(self.cleaned(HAIR_CACHE, "cfx"),))
        self.assertEqual(problems, [])
        points = stage.GetAttributeAtPath(f"{HERO}/hair.points")
        self.assertEqual([tuple(points.Get(frame)[1]) for frame in (1, 10)], [(0, 1, 0), (0, 9, 0)])


if __name__ == "__main__":
    unittest.main()
