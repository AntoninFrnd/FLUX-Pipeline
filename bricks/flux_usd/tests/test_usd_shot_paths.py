"""A native export cleaned at the path of its element in the shot, then read through the shot."""

from __future__ import annotations

import unittest

from flux_usd import DEPARTMENTS, AssetCopy, Element, Expected, check_file, clean_file
from pxr import Sdf, Usd, UsdGeom, UsdSkel
from test_usd_assembly import position
from test_usd_shot import FRIEND, HERO, LAYOUT, ShotTestCase
from usd_scenes import CHARACTER, HEADER, prim_paths, property_names

SMOKE = "/assets/fx/smoke01"

# What Maya writes for a character animated without moving its root: no transform on it.
AT_ORIGIN = """
def Xform "{name}"
{{
    def Xform "geo"
    {{
        def Mesh "body"
        {{
            point3f[] points.timeSamples = {{
                1: [({start}, 0, 0)],
                10: [({end}, 0, 0)],
            }}
        }}
    }}
}}
"""

SMOKE_EXPORT = """
def Xform "smoke"
{
    def Mesh "core"
    {
        point3f[] points.timeSamples = {
            1: [(0, 0, 0)],
            10: [(0, 5, 0)],
        }
        rel material:binding = </smoke/grey>
    }

    def Volume "cloud"
    {
        rel field:density = </smoke/cloud/density>

        def OpenVDBAsset "density"
        {
        }
    }

    def Material "grey"
    {
        token outputs:surface.connect = </smoke/grey/preview.outputs:surface>

        def Shader "preview"
        {
            token outputs:surface
        }
    }
}
"""

# An export of the shot itself: the element is at its place, among others.
WHOLE_SHOT = """
def Xform "assets"
{
    def Xform "char"
    {
        double3 xformOp:translate = (7, 7, 7)
        uniform token[] xformOpOrder = ["xformOp:translate"]

        def Xform "hero01"
        {
            def Mesh "body"
            {
                point3f[] points.timeSamples = {
                    1: [(0, 0, 0)],
                    10: [(1, 0, 0)],
                }
            }
        }

        def Xform "hero02"
        {
        }
    }
}

def Xform "sets"
{
}
"""


class ShotPathTestCase(ShotTestCase):
    def element(self, body, department, prim=HERO):
        """Clean the export *body* for *department* at *prim*; returns the element to give to the shot."""
        source = self.write(body if body.startswith("#usda") else HEADER.format(root="any") + body)
        result = self.folder / "publish" / f"{prim.rpartition('/')[2]}_{department}.usda"
        result.parent.mkdir(exist_ok=True)
        # The characters have LODs, an effect has none.
        lod = "" if department == "fx" else "high"
        self.report = clean_file(source, result, DEPARTMENTS[department], prim, 25, lod)
        return Element(prim, result)

    def layer_of(self, element):
        return Sdf.Layer.OpenAsAnonymous(str(element.file))

    def shot_of(self, **elements):
        """A shot with two characters placed by the layout."""
        hero = self.publish("hero", root_type="SkelRoot")
        copies = (AssetCopy("hero01", "char", hero), AssetCopy("hero02", "char", hero))
        return self.open(copies=copies, layers={"layout": (self.layer("layout.usda", LAYOUT),)}, elements=elements)

    def points(self, stage, prim, time):
        return tuple(UsdGeom.Mesh(stage.GetPrimAtPath(f"{prim}/geo/body")).GetPointsAttr().Get(time)[0])


class ShotTests(ShotPathTestCase):
    def test_animations_move_their_character_in_the_shot(self):
        hero = self.element(AT_ORIGIN.format(name="hero_rig", start=0, end=9), "anim")
        friend = self.element(AT_ORIGIN.format(name="hero_rig", start=100, end=109), "anim", FRIEND)
        shot = self.shot_of(animation=(hero, friend))

        self.assertEqual([self.points(shot, HERO, time) for time in (1, 10)], [(0, 0, 0), (9, 0, 0)])
        self.assertEqual([self.points(shot, FRIEND, time) for time in (1, 10)], [(100, 0, 0), (109, 0, 0)])
        # The layout placed them at 10 and 20: the animation holds the final position.
        self.assertEqual([position(shot.GetPrimAtPath(path)) for path in (HERO, FRIEND)], [(0, 0, 0), (0, 0, 0)])
        self.assertTrue(UsdSkel.Root(shot.GetPrimAtPath(HERO)))

    def test_simulation_replaces_the_points_and_keeps_the_place(self):
        moving = AT_ORIGIN.format(name="hero", start=0, end=9).replace(
            "{\n",
            '{\n    double3 xformOp:translate = (3, 0, 0)\n    uniform token[] xformOpOrder = ["xformOp:translate"]\n',
            1,
        )
        animation = self.element(moving, "anim")
        # The export of the simulation has another place, which must not reach the shot.
        simulation = self.element(moving.replace("(3, 0", "(8, 0").replace("(9, 0", "(50, 0"), "cfx")
        shot = self.shot_of(animation=(animation,), simulation=(simulation,))

        self.assertEqual([self.points(shot, HERO, time) for time in (1, 10)], [(0, 0, 0), (50, 0, 0)])
        self.assertEqual(position(shot.GetPrimAtPath(HERO)), (3, 0, 0))
        self.assertEqual(shot.GetRelationshipAtPath(f"{HERO}/geo/body.skel:skeleton").GetTargets(), [])

    def test_effect_exists_without_a_casting(self):
        shot = self.open(elements={"fx": (self.element(SMOKE_EXPORT, "fx", SMOKE),)})
        core = UsdGeom.Mesh(shot.GetPrimAtPath(f"{SMOKE}/core"))
        self.assertEqual([tuple(core.GetPointsAttr().Get(time)[0]) for time in (1, 10)], [(0, 0, 0), (0, 5, 0)])
        self.assertTrue(core.GetPrim().IsDefined())
        self.assertTrue(shot.GetPrimAtPath(SMOKE).IsModel())
        self.assertEqual(
            shot.GetRelationshipAtPath(f"{SMOKE}/cloud.field:density").GetTargets(), [f"{SMOKE}/cloud/density"]
        )

    def test_animation_never_adds_its_character_to_the_shot(self):
        report = self.build(elements={"animation": (self.element(CHARACTER, "anim"),)})
        self.assertEqual(self.codes_of(report), [("warning", "notCast")])


class CleaningTests(ShotPathTestCase):
    def test_links_follow(self):
        layer = self.layer_of(self.element(CHARACTER, "anim"))
        self.assertEqual(layer.defaultPrim, "assets")
        self.assertEqual(self.report.moved, {"/hero": HERO})
        source = layer.GetRelationshipAtPath(f"{HERO}/skel.skel:animationSource")
        self.assertEqual(source.targetPathList.explicitItems, [f"{HERO}/skel/Animation"])

        effect = self.layer_of(self.element(SMOKE_EXPORT, "fx", SMOKE))
        binding = effect.GetRelationshipAtPath(f"{SMOKE}/core.material:binding")
        surface = effect.GetAttributeAtPath(f"{SMOKE}/grey.outputs:surface")
        self.assertEqual(binding.targetPathList.explicitItems, [f"{SMOKE}/grey"])
        self.assertEqual(surface.connectionPathList.explicitItems, [f"{SMOKE}/grey/preview.outputs:surface"])

    def test_skeleton_binding_follows(self):
        layer = self.layer_of(self.element(CHARACTER, "rig"))
        binding = layer.GetRelationshipAtPath(f"{HERO}/geo/body.skel:skeleton")
        self.assertEqual(binding.targetPathList.explicitItems, [f"{HERO}/skel"])

    def test_cleaning_twice_changes_nothing(self):
        for department, body, prim in (
            ("anim", CHARACTER, HERO),
            ("cfx", CHARACTER, HERO),
            ("fx", SMOKE_EXPORT, SMOKE),
        ):
            with self.subTest(department):
                once = self.layer_of(self.element(body, department, prim)).ExportToString()
                twice = self.layer_of(self.element(once, department, prim)).ExportToString()
                self.assertEqual((self.report.removed, self.report.moved), ([], {}))
                self.assertEqual(once, twice)

    def test_export_of_the_whole_shot_gives_the_element_only(self):
        element = self.element(WHOLE_SHOT, "anim")
        layer = self.layer_of(element)
        self.assertEqual(prim_paths(layer), ["/assets", "/assets/char", HERO, f"{HERO}/body"])
        self.assertEqual(property_names(layer, "/assets/char"), [])
        self.assertLessEqual({"/sets", FRIEND}, {removal.prim for removal in self.report.removed})
        # The groups above an animation only lead to it.
        stage = Usd.Stage.Open(str(element.file))
        self.assertFalse(stage.GetPrimAtPath("/assets").IsDefined())

    def test_element_with_nothing_to_publish(self):
        still = 'def "assets" { def "char" { def Xform "hero01" { } } }\n'
        layer = self.layer_of(self.element(still, "cfx"))
        self.assertEqual(prim_paths(layer), ["/assets", "/assets/char", HERO])

    def test_path_must_be_a_prim_path(self):
        for wrong in ("", "/", "../hero", "/assets/old-tree", "hero.points", "/hero{lod=low}geo"):
            with self.subTest(wrong), self.assertRaises(ValueError):
                self.element(CHARACTER, "anim", wrong)


class CheckTests(ShotPathTestCase):
    def codes_at(self, element, department, prim):
        findings = check_file(element.file, DEPARTMENTS[department], Expected(prim, 25, (1, 10)))
        return [finding.code for finding in findings]

    def test_clean_files_have_no_problem(self):
        for department, body, prim in (
            ("anim", CHARACTER, HERO),
            ("cfx", CHARACTER, HERO),
            ("fx", SMOKE_EXPORT, SMOKE),
        ):
            with self.subTest(department):
                self.assertEqual(self.codes_at(self.element(body, department, prim), department, prim), [])

    def test_element_at_another_path(self):
        element = self.element(CHARACTER, "anim")
        self.assertEqual(self.codes_at(element, "anim", FRIEND), ["root"])
        self.assertEqual(self.codes_at(element, "anim", "hero"), ["root", "defaultPrim"])


if __name__ == "__main__":
    unittest.main()
