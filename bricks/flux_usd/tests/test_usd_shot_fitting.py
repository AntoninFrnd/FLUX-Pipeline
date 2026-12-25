"""Does the work of a shot go with the hero it casts: the LOD of a point cache, the joints of an animation."""

from __future__ import annotations

import unittest
from dataclasses import replace

from flux_usd import DEPARTMENTS, AssetCopy, Element, ShotPlan, build_shot, clean_file
from pxr import Sdf, Usd, UsdGeom, UsdSkel
from test_usd_component import GROOM, ComponentTestCase, rig_export
from usd_scenes import HEADER

HERO = "/assets/char/hero01"
IDENTITY = "((1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,1))"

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

ANIMATION = (
    HEADER.format(root="hero")
    + """
def SkelRoot "hero"
{{
    double3 xformOp:translate = (0, 0, 0)
    uniform token[] xformOpOrder = ["xformOp:translate"]

    def Skeleton "skel" (
        prepend apiSchemas = ["SkelBindingAPI"]
    )
    {{
        rel skel:animationSource = </hero/skel/Animation>

        def SkelAnimation "Animation"
        {{
            {joints}
            quatf[] rotations = {rotations}
            half3[] scales = {scales}
            float3[] translations.timeSamples = {{
                1: {first},
                10: {last},
            }}
        }}
    }}
}}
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


class StillHairTests(ShotOfAHeroTestCase):
    def setUp(self):
        super().setUp()
        made_on = {"geometry": self.version("model")}
        groom = self.publish("groom", GROOM)
        self.plan = replace(self.plan, groom=groom, made_on={**self.plan.made_on, "groom": made_on})
        joints = 'uniform token[] joints = ["root"]'
        animation = ANIMATION.format(
            joints=joints, rotations=[(1, 0, 0, 0)], scales=[(1, 1, 1)], first=[(0, 0, 0)], last=[(5, 0, 0)]
        )
        self.animation = self.cleaned(animation, "anim")

    def test_moving_character_without_a_groom_cache(self):
        problems, _ = self.shoot(animation=(self.animation,))
        self.assertEqual(problems, [("stillHair", str(self.animation.file))])

    def test_groom_cache_of_the_shot(self):
        problems, _ = self.shoot(animation=(self.animation,), simulation=(self.cleaned(HAIR_CACHE, "cfx"),))
        self.assertEqual(problems, [])


class JointTests(ShotOfAHeroTestCase):
    def setUp(self):
        super().setUp()
        rig = rig_export().replace('["root"]', '["root", "root/head"]')
        self.publish("rig", rig.replace(f"[{IDENTITY}]", f"[{IDENTITY}, {IDENTITY}]"), version=2)

    def animate(self, *joints, names="uniform token[] joints = {joints}"):
        """Each joint moves on its own axis: x for the first one, y for the second, by 0 then by 5."""
        quoted = ", ".join(f'"{joint}"' for joint in joints)
        axes = [(1, 0, 0) if joint == "root" else (0, 1, 0) for joint in joints]
        moves = [[tuple(value * move for value in axis) for axis in axes] for move in (0, 5)]
        text = ANIMATION.format(
            joints=names.format(joints=f"[{quoted}]"),
            rotations=[(1, 0, 0, 0)] * len(joints),
            scales=[(1, 1, 1)] * len(joints),
            first=moves[0],
            last=moves[1],
        )
        return self.cleaned(text, "anim")

    def joints(self, stage):
        """Where the root and the head go, at two frames."""
        cache = UsdSkel.Cache()
        cache.Populate(UsdSkel.Root(stage.GetPrimAtPath(HERO)), Usd.PrimDefaultPredicate)
        skeleton = cache.GetSkelQuery(UsdSkel.Skeleton(stage.GetPrimAtPath(f"{HERO}/skel")))
        places = []
        for frame in (1, 10):
            transforms = skeleton.ComputeJointLocalTransforms(frame)
            places.append([tuple(transform.ExtractTranslation()) for transform in transforms])
        return places

    def test_joints_in_another_order_still_move_the_right_ones(self):
        for joints in (("root", "root/head"), ("root/head", "root")):
            with self.subTest(joints=joints):
                problems, stage = self.shoot(animation=(self.animate(*joints),))
                self.assertEqual(problems, [])
                stage.Reload()
                self.assertEqual(self.joints(stage), [[(0, 0, 0), (0, 0, 0)], [(5, 0, 0), (0, 5, 0)]])

    def test_joint_that_the_rig_does_not_have(self):
        animation = self.animate("root", "root/neck")
        problems, stage = self.shoot(animation=(animation,))
        self.assertEqual(problems, [("joints", str(animation.file))])
        # What the finding is about: the head does not move.
        self.assertEqual(self.joints(stage)[1], [(5, 0, 0), (0, 0, 0)])

    def test_animation_that_does_not_name_its_joints(self):
        animation = self.animate("root/head", "root", names="")
        self.assertEqual(self.shoot(animation=(animation,))[0], [("joints", str(animation.file))])

    def is_skinned(self, stage):
        cache = UsdSkel.Cache()
        cache.Populate(UsdSkel.Root(stage.GetPrimAtPath(HERO)), Usd.PrimDefaultPredicate)
        query = cache.GetSkinningQuery(stage.GetPrimAtPath(f"{HERO}/geo/body"))
        return bool(query) and query.HasJointInfluences()

    def test_cached_points_leave_the_rig(self):
        """The cache was made on the animated character: its rig would move the points a second time."""
        animation = self.animate("root", "root/head")
        points = [(0, index, 0) for index in range(6)]
        cache = self.cleaned(CACHE.format(first=points, last=points), "cfx", "high")
        self.assertTrue(self.is_skinned(self.shoot(animation=(animation,))[1]))
        problems, stage = self.shoot(animation=(animation,), simulation=(cache,))
        self.assertEqual(problems, [])
        stage.Reload()
        self.assertFalse(self.is_skinned(stage))

    def test_skeleton_at_another_path_is_found_by_its_joints(self):
        problems, stage = self.shoot(animation=(self.renamed(self.animate("root", "root/head")),))
        self.assertEqual(problems, [])
        self.assertEqual(self.joints(stage), [[(0, 0, 0), (0, 0, 0)], [(5, 0, 0), (0, 5, 0)]])

    def test_skeleton_at_another_path_with_other_joints(self):
        moved = self.renamed(self.animate("root", "root/neck"))
        self.assertEqual(self.shoot(animation=(moved,))[0], [("joints", str(moved.file))])

    def renamed(self, animation):
        """The same animation, from a program that names the skeleton its own way."""
        layer = Sdf.Layer.OpenAsAnonymous(str(animation.file))
        text = layer.ExportToString().replace('"skel"', '"armature"').replace("/skel", "/armature")
        return Element(HERO, self.write(text, "moved.usda"))


if __name__ == "__main__":
    unittest.main()
