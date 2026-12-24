"""A shot built from its casting and its departments: who wins on each opinion, and when the build waits."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from flux_usd.core.assembly_plan import AssemblyPlan, AssetCopy
from flux_usd.core.shot_plan import SHOT_ORDER, Content, Element, ShotPlan, read_shot_plan
from flux_usd.services.assembly.assembly import build_assembly
from flux_usd.services.assembly.shot import build_shot
from pxr import Sdf, Usd, UsdGeom, UsdSkel
from test_usd_assembly import AssemblyTestCase, position

HERO, FRIEND = "/assets/char/hero01", "/assets/char/hero02"

LAYOUT = """
over "assets"
{
    over "char"
    {
        over "hero01"
        {
            double3 xformOp:translate = (10, 0, 0)
            uniform token[] xformOpOrder = ["xformOp:translate"]
        }

        over "hero02"
        {
            double3 xformOp:translate = (20, 0, 0)
            uniform token[] xformOpOrder = ["xformOp:translate"]
        }
    }

    over "prop"
    {
        over "crate01" (
            variants = {
                string lod = "low"
            }
        )
        {
            double3 xformOp:translate = (30, 0, 0)
            uniform token[] xformOpOrder = ["xformOp:translate"]
        }
    }
}

def Xform "cameras"
{
    def Camera "shotCam"
    {
        float focalLength = 35
        float focusDistance = 5
    }
}
"""

CAMERA = """
over "cameras"
{
    over "shotCam"
    {
        float focalLength.timeSamples = { 1: 50, 10: 80 }
    }
}
"""

# The layout wrote a translate and the animation writes a matrix: the whole transform must be replaced, not a part.
ANIMATION = """
over "assets"
{{
    over "char"
    {{
        over "{name}" (
            variants = {{
                string lod = "high"
            }}
        )
        {{
            matrix4d xformOp:transform.timeSamples = {{
                1: ((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), ({start}, 0, 0, 1)),
                10: ((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), ({end}, 0, 0, 1)),
            }}
            uniform token[] xformOpOrder = ["xformOp:transform"]

            over "geo"
            {{
                over "body"
                {{
                    point3f[] points.timeSamples = {{
                        1: [({start}, 0, 0)],
                        10: [({end}, 0, 0)],
                    }}
                }}
            }}
        }}
    }}
}}
"""

SEQUENCE_LIGHT = """
def Xform "lights"
{
    def DistantLight "sun"
    {
        float inputs:intensity = 1
        color3f inputs:color = (1, 0.5, 0)
    }

    def DistantLight "fill"
    {
        float inputs:intensity = 2
    }
}
"""

SHOT_LIGHT = """
over "lights"
{
    over "sun"
    {
        float inputs:intensity = 5
    }
}

over "assets"
{
    over "prop"
    {
        over "crate02"
        {
            token visibility = "invisible"
        }
    }
}
"""

SEQUENCE_DECOR = """
def "sets" (
    kind = "group"
)
{
    def "street" (
        prepend references = @../../street/proj_street.usda@
    )
    {
    }
}
"""

LAMP_SWING = """
over "sets"
{
    over "street"
    {
        over "prop"
        {
            over "lamp01"
            {
                uniform token[] xformOpOrder = []

                over "geo"
                {
                    custom int swing = 1
                }
            }
        }
    }
}
"""

ANIMATION_WITHOUT_TRANSFORM = """
over "assets"
{
    over "char"
    {
        over "hero01"
        {
        }
    }
}
"""

PROBE = """
def "probe"
{{
    custom string {attribute} = "{writer}"
}}
"""


class ShotTestCase(AssemblyTestCase):
    """A temporary project with what a shot reads."""

    def setUp(self):
        super().setUp()
        self.built = self.folder / "shot"

    def build(self, **options):
        return build_shot(ShotPlan("proj_sh0020", 25, (1, 10), **options), self.built)

    def open(self, **options):
        report = self.build(**options)
        self.assertEqual(report.findings, [])
        return Usd.Stage.Open(report.files[0])

    def animation(self, name, version, start, end):
        """The animation of one character, behind its own pointer."""
        self.layer(f"anim/{version}/{name}.usda", ANIMATION.format(name=name, start=start, end=end))
        header = f"#usda 1.0\n(\n    subLayers = [@../{version}/{name}.usda@]\n    timeCodesPerSecond = 25\n)\n"
        return Element(f"/assets/char/{name}", self.write(header, f"anim/live/{name}.usda"))

    def sequence_decor(self):
        """The decor of the sequence: a street with two lamps."""
        lamp = self.publish("lamp")
        lamps = tuple(AssetCopy(name, "prop", lamp) for name in ("lamp01", "lamp02"))
        build_assembly(AssemblyPlan("street", "proj_street", 25, lamps), self.folder / "street")
        return self.layer("sequence/decor/decor.usda", SEQUENCE_DECOR)


class WholeShotTests(ShotTestCase):
    """One shot with everything in it, each test reads some opinions."""

    def setUp(self):
        super().setUp()
        hero = self.publish("hero", root_type="SkelRoot")
        self.publish("crate")
        crate = self.publish("crate", "v002")
        copies = (
            AssetCopy("hero01", "char", hero),
            AssetCopy("hero02", "char", hero, {"model": "damaged"}),
            AssetCopy("crate01", "prop", crate),
            AssetCopy("crate02", "prop", self.folder / "assets/crate/v001/component.usda"),
        )
        layers = {
            "camera": (self.layer("camera/live/camera.usda", CAMERA),),
            "layout": (self.layer("layout/live/layout.usda", LAYOUT),),
            "lighting": (self.layer("lighting/live/light.usda", SHOT_LIGHT),),
            "sequence": (self.layer("sequence/light/light.usda", SEQUENCE_LIGHT), self.sequence_decor()),
        }
        animations = (self.animation("hero01", "v001", 0, 9), self.animation("hero02", "v002", 100, 109))
        self.stage = self.open(copies=copies, layers=layers, elements={"animation": animations})

    def value(self, attribute, time=1):
        return self.stage.GetAttributeAtPath(attribute).Get(time)

    def test_animation_wins_over_the_layout(self):
        hero, friend = (self.stage.GetPrimAtPath(path) for path in (HERO, FRIEND))
        self.assertEqual([position(hero, time) for time in (1, 10)], [(0, 0, 0), (9, 0, 0)])
        self.assertEqual([position(friend, time) for time in (1, 10)], [(100, 0, 0), (109, 0, 0)])
        self.assertEqual(self.value(f"{FRIEND}/geo/body.points", 10)[0], (109, 0, 0))

    def test_layout_wins_over_the_casting(self):
        self.assertEqual(position(self.stage.GetPrimAtPath("/assets/prop/crate01")), (30, 0, 0))
        self.assertEqual(self.value("/assets/prop/crate01.pointCount"), 4)

    def test_casting_chooses_version_and_variant(self):
        versions = [self.value(f"/assets/prop/{name}.publishedAs") for name in ("crate01", "crate02")]
        self.assertEqual(versions, ["v002", "v001"])
        doors = [bool(self.stage.GetPrimAtPath(f"{path}/geo/door")) for path in (HERO, FRIEND)]
        self.assertEqual(doors, [True, False])

    def test_camera_wins_over_the_layout(self):
        self.assertEqual([self.value("/cameras/shotCam.focalLength", time) for time in (1, 10)], [50, 80])
        self.assertEqual(self.value("/cameras/shotCam.focusDistance"), 5)

    def test_shot_light_wins_over_the_sequence_light(self):
        self.assertEqual(self.value("/lights/sun.inputs:intensity"), 5)
        self.assertEqual(self.value("/lights/sun.inputs:color"), (1, 0.5, 0))
        self.assertEqual(self.value("/lights/fill.inputs:intensity"), 2)

    def test_lighting_hides_a_prop(self):
        crates = [self.stage.GetPrimAtPath(f"/assets/prop/{name}") for name in ("crate01", "crate02")]
        visibilities = [UsdGeom.Imageable(crate).ComputeVisibility() for crate in crates]
        self.assertEqual(visibilities, ["inherited", "invisible"])

    def test_models_and_types(self):
        self.assertTrue(UsdSkel.Root(self.stage.GetPrimAtPath(HERO)))
        for path in (HERO, "/assets/prop/crate01", "/sets/street", "/sets/street/prop/lamp01"):
            self.assertTrue(self.stage.GetPrimAtPath(path).IsModel(), path)

    def test_time(self):
        self.assertEqual((self.stage.GetStartTimeCode(), self.stage.GetEndTimeCode()), (1, 10))
        self.assertEqual(self.stage.GetTimeCodesPerSecond(), 25)

    def test_every_path_is_relative(self):
        files = list(self.built.rglob("*.usda"))
        names: set[str] = set()
        for file in files:
            names.add(file.relative_to(self.built).as_posix())
        cast = {f"casting/{name}.usda" for name in ("component", "crate", "hero")}
        self.assertEqual(names, {"proj_sh0020.usda", "animation.usda", "casting.usda", *cast})
        for file in files:
            for path in Sdf.Layer.OpenAsAnonymous(str(file)).GetExternalReferences():
                self.assertTrue(path.startswith(("./", "../")), path)


class ShotRuleTests(ShotTestCase):
    def test_order_of_the_departments(self):
        """Every department writes the same value: the strongest wins, then the next one once it is gone."""
        departments = [name for name, content in SHOT_ORDER.items() if content is not Content.CASTING]
        files = {
            name: self.layer(f"{name}.usda", PROBE.format(attribute="writer", writer=name)) for name in departments
        }

        winners = []
        while files:
            layers = {name: (file,) for name, file in files.items() if SHOT_ORDER[name] is Content.LAYERS}
            elements = {name: (Element("/probe", files[name]),) for name in files.keys() - layers.keys()}
            stage = Usd.Stage.Open(self.build(layers=layers, elements=elements).files[0])
            winners.append(stage.GetAttributeAtPath("/probe.writer").Get())
            # Released, or USD would answer with this stage for the next one, written on the same path.
            del stage
            del files[winners[-1]]

        expected = "render lighting overrides cullLod fx simulation crowd animation camera layout lod sequence"
        self.assertEqual(winners, expected.split())

    def test_shot_turns_off_the_decor_of_the_sequence(self):
        stage = self.open(layers={"sequence": (self.sequence_decor(),)}, removed=("/sets/street",))
        self.assertFalse(stage.GetPrimAtPath("/sets/street").IsActive())

    def test_decor_cast_by_the_shot_replaces_the_one_of_the_sequence(self):
        crate = AssetCopy("crate01", "prop", self.publish("crate"))
        decor = build_assembly(AssemblyPlan("street", "proj_street", 25, (crate,)), self.folder / "other").files[0]
        copy = AssetCopy("street", "set", Path(decor), is_decor=True)
        stage = self.open(copies=(copy,), layers={"sequence": (self.sequence_decor(),)})
        props = stage.GetPrimAtPath("/sets/street/prop").GetChildren()
        self.assertEqual([prop.GetName() for prop in props], ["crate01"])

    def test_animation_inside_a_decor_detaches_only_its_copy(self):
        lamp = Element("/sets/street/prop/lamp01", self.layer("anim/lamp01.usda", LAMP_SWING))
        stage = self.open(layers={"sequence": (self.sequence_decor(),)}, elements={"animation": (lamp,)})
        self.assertEqual(stage.GetAttributeAtPath("/sets/street/prop/lamp01/geo.swing").Get(), 1)
        shared = [stage.GetPrimAtPath(f"/sets/street/prop/{name}").IsInstance() for name in ("lamp01", "lamp02")]
        self.assertEqual(shared, [False, True])

    def test_files_of_one_element_add_up_only_in_simulation(self):
        cloth = Element("/probe", self.layer("cloth.usda", PROBE.format(attribute="cloth", writer="cloth")))
        groom = Element("/probe", self.layer("groom.usda", PROBE.format(attribute="groom", writer="groom")))
        stage = self.open(elements={"simulation": (cloth, groom)})
        writers = [stage.GetAttributeAtPath(f"/probe.{name}").Get() for name in ("cloth", "groom")]
        self.assertEqual(writers, ["cloth", "groom"])

        with self.assertRaises(ValueError):
            self.build(elements={"animation": (cloth, groom)})

    def test_waits_for_an_element_at_another_path(self):
        file = self.layer("anim.usda", 'over "hero01"\n{\n}\n')
        report = self.build(elements={"animation": (Element(HERO, file),)})
        self.assert_waits(report, "misplaced", self.built)

    def test_waits_for_a_missing_version(self):
        report = self.build(layers={"layout": (self.folder / "layout/v004/layout.usda",)})
        self.assert_waits(report, "missingFile", self.built)

    def test_warns_about_a_file_on_another_drive(self):
        layout = self.layer("layout.usda", LAYOUT)
        with mock.patch("os.path.relpath", side_effect=ValueError):
            report = self.build(layers={"layout": (layout,)})
        self.assertEqual(self.codes_of(report), [("warning", "absolutePath")])
        self.assertEqual(report.findings[0].where, str(layout))

    def test_animation_of_a_character_that_is_not_cast(self):
        report = self.build(elements={"animation": (self.animation("hero01", "v001", 0, 9),)})
        self.assertEqual(self.codes_of(report), [("warning", "notCast")])

    def test_animation_without_a_root_transform(self):
        hero = AssetCopy("hero01", "char", self.publish("hero"))
        element = Element(HERO, self.layer("anim.usda", ANIMATION_WITHOUT_TRANSFORM))
        report = self.build(copies=(hero,), elements={"animation": (element,)})
        self.assertEqual(self.codes_of(report), [("warning", "noRootTransform")])

    def test_plan_that_makes_no_sense(self):
        file = self.folder / "any.usda"
        oaks = (AssetCopy("oak01", "prop", file), AssetCopy("oak01", "tree", file))
        for options in (
            {"layers": {"casting": (file,)}},
            {"layers": {"animation": (file,)}},
            {"layers": {"lightning": (file,)}},
            {"elements": {"layout": (Element(HERO, file),)}},
            {"copies": oaks},
        ):
            with self.subTest(options), self.assertRaises(ValueError):
                ShotPlan("proj_sh0020", 25, (1, 10), **options)

    def test_plan_in_json(self):
        document = {
            "file_stem": "proj_sh0020",
            "fps": 25,
            "frame_range": [1, 10],
            "copies": [{"name": "hero01", "asset_type": "char", "file": "hero.usda", "variants": {"lod": "low"}}],
            "layers": {"layout": ["layout.usda"]},
            "elements": {"animation": [{"prim": HERO, "file": "anim.usda"}]},
            "removed": ["/sets/street"],
        }
        expected = ShotPlan(
            file_stem="proj_sh0020",
            fps=25,
            frame_range=(1, 10),
            copies=(AssetCopy("hero01", "char", self.folder / "hero.usda", {"lod": "low"}),),
            layers={"layout": (self.folder / "layout.usda",)},
            elements={"animation": (Element(HERO, self.folder / "anim.usda"),)},
            removed=("/sets/street",),
        )
        self.assertEqual(read_shot_plan(json.loads(json.dumps(document)), self.folder), expected)

        for wrong in ({**document, "color": "red"}, {"fps": 25}):
            with self.assertRaises(ValueError):
                read_shot_plan(wrong, self.folder)


if __name__ == "__main__":
    unittest.main()
