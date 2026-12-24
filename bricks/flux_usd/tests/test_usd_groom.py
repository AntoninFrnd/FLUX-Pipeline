"""The hair of a hero: published alone, part of the asset, then replaced by its cache in a shot."""

from __future__ import annotations

import unittest

from flux_usd import DEPARTMENTS, AssetCopy, Element, Expected, ShotPlan, build_shot, check_file, clean_file
from pxr import Usd, UsdGeom, UsdSkel
from test_usd_component import ComponentTestCase
from usd_scenes import GROOM, HEADER, prim_paths

HAIR = "/assets/char/hero01/groom/hair"

HAIR_CACHE = (
    HEADER.format(root="hero")
    + """
def Xform "hero"
{
    def Xform "groom"
    {
        def BasisCurves "hair"
        {
            int[] curveVertexCounts.timeSamples = {
                1: [2, 2],
                10: [2],
            }
            point3f[] points.timeSamples = {
                1: [(0, 0, 0), (0, 1, 0), (1, 0, 0), (1, 1, 0)],
                10: [(0, 0, 0), (9, 1, 0)],
            }
        }
    }
}
"""
)


class GroomTests(ComponentTestCase):
    def codes_of(self, export):
        self.write(export)
        result = self.folder / "groom.usda"
        clean_file(self.folder / "export.usda", result, DEPARTMENTS["groom"], "hero", 25)
        return [finding.code for finding in check_file(result, DEPARTMENTS["groom"], Expected("hero", 25))]

    def asset(self, groom=GROOM):
        made_on = {"geometry": self.version("model")}
        plan = self.publish_hero()
        plan = type(plan)(
            plan.name,
            plan.file_stem,
            plan.geometry,
            rig=plan.rig,
            groom=self.publish("groom", groom),
            made_on={"rig": made_on, "groom": made_on},
        )
        return plan, self.build(plan)

    def shot(self, **elements):
        """The hero cast in a shot, with the *elements* of its departments."""
        self.asset()
        copy = AssetCopy("hero01", "char", self.component / "hero_component.usda")
        report = build_shot(ShotPlan("sh", 25, (1, 10), copies=(copy,), elements=elements), self.folder / "shot")
        self.assertEqual(report.findings, [])
        stage = Usd.Stage.Open(report.files[0])
        # A prim does not keep its stage alive.
        self.addCleanup(lambda: stage)
        return stage

    def test_only_the_curves_are_published_at_rest(self):
        report, layer = self.clean(GROOM, "groom")
        self.assertEqual(prim_paths(layer), ["/hero", "/hero/groom", "/hero/groom/hair"])
        self.assertEqual(layer.GetPrimAtPath("/hero").typeName, "")
        hair = layer.GetPrimAtPath("/hero/groom/hair")
        self.assertEqual([tuple(point) for point in hair.attributes["points"].default][1], (0, 1, 0))
        self.assertNotIn("material:binding", hair.properties)
        self.assertIn("skel:skeleton", hair.properties)
        self.assertIn(("/hero/scalp", "Mesh"), [(removal.prim, removal.what) for removal in report.removed])

    def test_clean_groom_has_no_problem(self):
        self.assertEqual(self.codes_of(GROOM), [])

    def test_curves_that_cannot_be_drawn(self):
        self.assertEqual(self.codes_of(GROOM.replace("[2, 2]", "[2, 3]")), ["curvePoints"])
        no_curves = GROOM.replace('BasisCurves "hair"', 'Mesh "hair"')
        self.assertIn("empty", self.codes_of(no_curves))

    def test_hair_without_weights_is_not_a_problem_of_the_rig(self):
        loose = GROOM.replace("primvars:skel:joint", "primvars:other")
        self.assertEqual(self.asset(loose)[1][1], [])

    def test_wrong_weights_wait_for_the_groom(self):
        plan, (report, findings) = self.asset(GROOM.replace("[1, 1, 1, 1]", "[1, 1]"))
        self.assertEqual(findings, [("blocking", "skinPoints")])
        self.assertEqual(report.findings[0].where, str(plan.groom))

    def test_hair_follows_the_skeleton_without_a_cache(self):
        hair = self.shot().GetPrimAtPath(HAIR)
        self.assertEqual(hair.GetTypeName(), "BasisCurves")
        self.assertEqual(UsdSkel.BindingAPI(hair).GetInheritedSkeleton().GetPath(), "/assets/char/hero01/skel")
        self.assertEqual(UsdGeom.Xformable(hair).ComputeLocalToWorldTransform(1).ExtractTranslation(), (0, 2, 0))

    def test_cache_replaces_the_hair_and_its_skeleton(self):
        cache = self.folder / "cache.usda"
        clean_file(self.write(HAIR_CACHE), cache, DEPARTMENTS["cfx"], "/assets/char/hero01", 25)
        hair = self.shot(simulation=(Element("/assets/char/hero01", cache),)).GetPrimAtPath(HAIR)
        curves = UsdGeom.BasisCurves(hair)
        shape = [
            (list(curves.GetCurveVertexCountsAttr().Get(t)), tuple(curves.GetPointsAttr().Get(t)[1])) for t in (1, 10)
        ]
        self.assertEqual(shape, [([2, 2], (0, 1, 0)), ([2], (9, 1, 0))])
        self.assertEqual(UsdSkel.BindingAPI(hair).GetSkeletonRel().GetTargets(), [])


if __name__ == "__main__":
    unittest.main()
