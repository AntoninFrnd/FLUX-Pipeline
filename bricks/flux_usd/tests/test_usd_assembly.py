"""A decor built from published assets: what is read, what wins, and when the build waits."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from flux_usd.core.assembly_plan import AssemblyPlan, AssetCopy, read_assembly_plan
from flux_usd.services.assembly.assembly import build_assembly
from flux_usd.services.assembly.layers import open_unloaded
from pxr import Sdf, Usd, UsdGeom
from usd_scenes import UsdSceneTestCase

STAGE = """#usda 1.0
(
    {metadata}
    metersPerUnit = 1
    upAxis = "Y"
    framesPerSecond = 25
    timeCodesPerSecond = 25
)
"""

# The contract of an assembled asset: kind, class and variant names before the payload, everything else behind it.
COMPONENT = (
    STAGE.format(metadata='defaultPrim = "{name}"')
    + """
class "__class__"
{{
    class "{name}"
    {{
    }}
}}

def "{name}" (
    prepend inherits = </__class__/{name}>
    kind = "component"
    prepend payload = @./payload.usda@
    prepend variantSets = ["model", "lod"]
)
{{
    variantSet "model" = {{
        "clean" {{
        }}
        "damaged" {{
        }}
    }}
    variantSet "lod" = {{
        "high" {{
        }}
        "low" {{
        }}
    }}
}}
"""
)
PAYLOAD = (
    STAGE.format(metadata='defaultPrim = "{name}"')
    + """
def {root_type} "{name}" (
    variants = {{
        string model = "clean"
        string lod = "high"
    }}
    prepend variantSets = ["model", "lod"]
)
{{
    custom string publishedAs = "{version}"

    def Xform "geo"
    {{
        def Mesh "body"
        {{
        }}
    }}

    variantSet "model" = {{
        "clean" {{
            over "geo"
            {{
                def Mesh "door"
                {{
                }}
            }}
        }}
        "damaged" {{
        }}
    }}
    variantSet "lod" = {{
        "high" {{
            custom int pointCount = 8
        }}
        "low" {{
            custom int pointCount = 4
        }}
    }}
}}
"""
)

DRESSING = """
over "street"
{
    over "prop"
    {
        over "lamp01"
        {
            double3 xformOp:translate = (3, 0, 0)
            uniform token[] xformOpOrder = ["xformOp:translate"]
        }

        over "lamp02" (
            variants = {
                string lod = "low"
            }
        )
        {
            double3 xformOp:translate = (6, 0, 0)
            uniform token[] xformOpOrder = ["xformOp:translate"]
        }
    }
}
"""


class AssemblyTestCase(UsdSceneTestCase):
    """A temporary project where a test publishes assets behind their `live/` pointer."""

    def publish(self, name, version="v001", root_type="Xform"):
        """Write an assembled asset in its version folder and move the pointer on it; returns the pointer."""
        for file, text in (("component", COMPONENT), ("payload", PAYLOAD)):
            content = text.format(name=name, version=version, root_type=root_type)
            self.write(content, f"assets/{name}/{version}/{file}.usda")
        return self.point(name, f"../{version}/component.usda")

    def point(self, name, target):
        metadata = f'defaultPrim = "{name}"\n    subLayers = [@{target}@]'
        return self.write(STAGE.format(metadata=metadata), f"assets/{name}/live/{name}.usda")

    def layer(self, name, body):
        """A department file whose prims have the paths of the decor or of the shot."""
        return self.write(STAGE.format(metadata="") + body, name)

    def codes_of(self, report):
        return [(finding.level.value, finding.code) for finding in report.findings]

    def assert_waits(self, report, code, folder):
        self.assertEqual(self.codes_of(report), [("blocking", code)])
        self.assertEqual(report.files, [])
        self.assertFalse(folder.exists())


def position(prim, time=1):
    return tuple(UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(time).ExtractTranslation())


class AssemblyTests(AssemblyTestCase):
    def setUp(self):
        super().setUp()
        self.built = self.folder / "street" / "assembly"

    def build(self, *copies, **options):
        return build_assembly(AssemblyPlan("street", "proj_street", 25, copies, **options), self.built)

    def open(self, *copies, **options):
        report = self.build(*copies, **options)
        self.assertEqual(report.findings, [])
        return Usd.Stage.Open(report.files[0])

    def lamp(self, name="lamp01", **options):
        return AssetCopy(name, "prop", self.folder / "assets/lamp/live/lamp.usda", **options)

    def lamps_of(self, stage):
        return [stage.GetPrimAtPath(f"/street/prop/{name}") for name in ("lamp01", "lamp02")]

    def test_hierarchy(self):
        self.publish("lamp")
        stage = self.open(self.lamp())

        self.assertEqual(stage.GetDefaultPrim().GetPath(), "/street")
        prims = [stage.GetPrimAtPath(path) for path in ("/street", "/street/prop", "/street/prop/lamp01")]
        self.assertEqual([Usd.ModelAPI(prim).GetKind() for prim in prims], ["assembly", "group", "component"])
        self.assertTrue(prims[-1].IsModel())
        self.assertEqual((stage.GetTimeCodesPerSecond(), UsdGeom.GetStageMetersPerUnit(stage)), (25, 1))

    def test_paths_are_relative_and_follow_live(self):
        self.publish("lamp")
        report = self.build(self.lamp())
        self.assertEqual(
            [Path(file).name for file in report.files], ["proj_street.usda", "payload.usda", "contents.usda"]
        )

        paths = [Sdf.Layer.OpenAsAnonymous(file).GetExternalReferences() for file in report.files]
        expected = [["./payload.usda"], ["./contents.usda"], ["../../assets/lamp/live/lamp.usda"]]
        self.assertEqual([list(found) for found in paths], expected)

    def test_republished_asset_shows_up_without_building(self):
        self.publish("lamp")
        entry = self.build(self.lamp()).files[0]
        self.publish("lamp", "v002")
        stage = Usd.Stage.Open(entry)
        self.assertEqual(stage.GetAttributeAtPath("/street/prop/lamp01.publishedAs").Get(), "v002")

    def test_chosen_version_stays(self):
        self.publish("lamp")
        self.publish("lamp", "v002")
        chosen = AssetCopy("lamp02", "prop", self.folder / "assets/lamp/v001/component.usda")
        stage = self.open(self.lamp(), chosen)
        self.assertEqual([lamp.GetAttribute("publishedAs").Get() for lamp in self.lamps_of(stage)], ["v002", "v001"])

    def test_dressing_places_the_copies_and_wins(self):
        self.publish("lamp")
        copies = (self.lamp(), self.lamp("lamp02", variants={"model": "damaged", "lod": "high"}))
        stage = self.open(*copies, layers=(self.layer("dressing/live/street.usda", DRESSING),))

        lamps = self.lamps_of(stage)
        self.assertEqual([position(lamp) for lamp in lamps], [(3, 0, 0), (6, 0, 0)])
        self.assertEqual([lamp.GetAttribute("pointCount").Get() for lamp in lamps], [8, 4])
        doors = [bool(stage.GetPrimAtPath(f"/street/prop/{name}/geo/door")) for name in ("lamp01", "lamp02")]
        self.assertEqual(doors, [True, False])

    def test_only_assets_are_shared(self):
        self.publish("lamp")
        house = build_assembly(AssemblyPlan("house", "proj_house", 25, (self.lamp(),)), self.folder / "house").files[0]
        inner = AssetCopy("house01", "set", Path(house), is_decor=True)
        stage = self.open(self.lamp(), self.lamp("lamp02"), inner)

        first, second = self.lamps_of(stage)
        self.assertTrue(first.IsInstance())
        self.assertEqual(first.GetPrototype(), second.GetPrototype())
        self.assertFalse(stage.GetPrimAtPath("/street/set/house01").IsInstance())
        self.assertTrue(stage.GetPrimAtPath("/street/set/house01/prop/lamp01").IsInstance())

    def test_decor_inside_a_decor_is_opened_without_the_geometry(self):
        self.publish("lamp")
        inner = AssemblyPlan("house", "proj_house", 25, (self.lamp(),))
        house = Path(build_assembly(inner, self.folder / "house").files[0])
        self.build(AssetCopy("house01", "set", house, is_decor=True))
        entry = Sdf.Layer.OpenAsAnonymous(str(self.built / "proj_street.usda"))
        entry.GetPrimAtPath("/street").payloadList.explicitItems = [Sdf.Payload(str(self.built / "payload.usda"))]
        stage = open_unloaded(entry)
        lamp = stage.GetPrimAtPath("/street/set/house01/prop/lamp01")
        self.assertTrue(lamp)
        self.assertFalse(lamp.IsLoaded())

    def test_size_known_before_loading_counts_the_scattered_stones(self):
        self.publish("lamp")
        payload = self.folder / "assets/lamp/v001/payload.usda"
        text = payload.read_text(encoding="utf-8")
        stone = 'def Cube "stone"\n{\n}\n'
        payload.write_text(text.replace('def Xform "geo"', f'{stone}def Xform "geo"', 1), encoding="utf-8")
        pebbles = """
over "street"
{
    def PointInstancer "pebbles"
    {
        rel prototypes = </street/pebbles/stone>
        int[] protoIndices = [0, 0]
        point3f[] positions = [(0, 0, 0), (15, 0, 0)]

        def "stone" (
            prepend references = @../assets/lamp/live/lamp.usda@
        )
        {
        }
    }
}
"""
        file = self.build(self.lamp(), layers=(self.layer("dressing/street.usda", pebbles),)).files[0]
        stage = Usd.Stage.Open(file, Usd.Stage.LoadNone)
        size = UsdGeom.ModelAPI(stage.GetDefaultPrim()).GetExtentsHintAttr().Get()
        self.assertEqual((tuple(size[0]), tuple(size[1])), ((-1, -1, -1), (16, 1, 1)))

    def test_type_of_a_character_stays(self):
        file = self.publish("hero", root_type="SkelRoot")
        stage = self.open(AssetCopy("hero01", "char", file))
        self.assertEqual(stage.GetPrimAtPath("/street/char/hero01").GetTypeName(), "SkelRoot")

    def test_variant_the_asset_lost(self):
        self.publish("lamp")
        report = self.build(self.lamp(variants={"model": "snowy"}), self.lamp("lamp02", variants={"lod": "low"}))
        self.assertEqual(self.codes_of(report), [("warning", "lostVariant")])
        self.assertEqual(report.findings[0].where, "/street/prop/lamp01")
        self.assertEqual(len(report.files), 3)

    def test_variant_the_asset_retired(self):
        self.publish("lamp")
        file = self.folder / "assets/lamp/v001/component.usda"
        mark = 'customData = {\ndictionary retiredVariants = {\nstring[] model = ["damaged"]\n}\n}\n'
        text = file.read_text(encoding="utf-8")
        file.write_text(text.replace('kind = "component"', f'{mark}kind = "component"', 1), encoding="utf-8")
        report = self.build(self.lamp(variants={"model": "damaged"}))
        self.assertEqual(self.codes_of(report), [("warning", "retiredVariant")])

    def test_warns_about_a_file_on_another_drive(self):
        self.publish("lamp")
        with mock.patch("os.path.relpath", side_effect=ValueError):
            report = self.build(self.lamp())
        self.assertEqual(self.codes_of(report), [("warning", "absolutePath")])
        self.assertEqual(len(report.files), 3)

    def test_waits_for_a_missing_asset(self):
        self.assert_waits(self.build(self.lamp()), "missingFile", self.built)

    def test_waits_for_a_pointer_to_a_missing_version(self):
        self.point("lamp", "../v009/component.usda")
        self.assert_waits(self.build(self.lamp()), "missingFile", self.built)

    def test_waits_for_an_unreadable_asset(self):
        self.write("not usd", "assets/lamp/live/lamp.usda")
        self.assert_waits(self.build(self.lamp()), "unreadable", self.built)

    def test_waits_for_an_asset_without_default_prim(self):
        self.write("#usda 1.0\n", "assets/lamp/live/lamp.usda")
        self.assert_waits(self.build(self.lamp()), "defaultPrim", self.built)

    def test_waits_for_a_missing_dressing(self):
        self.publish("lamp")
        report = self.build(self.lamp(), layers=(self.folder / "dressing.usda",))
        self.assert_waits(report, "missingFile", self.built)

    def test_names_that_cannot_be_prims(self):
        with self.assertRaises(ValueError):
            self.build(self.lamp("old lamp"))
        with self.assertRaises(ValueError):
            self.build(self.lamp(), self.lamp())

    def test_plan_in_json(self):
        document = {
            "name": "street",
            "file_stem": "proj_street",
            "fps": 25,
            "copies": [{"name": "lamp01", "asset_type": "prop", "file": "assets/lamp/live/lamp.usda"}],
            "layers": ["dressing.usda"],
        }
        plan = read_assembly_plan(json.loads(json.dumps(document)), self.folder)
        self.assertEqual(
            plan, AssemblyPlan("street", "proj_street", 25, (self.lamp(),), (self.folder / "dressing.usda",))
        )

        for wrong in ({**document, "color": "red"}, {"name": "street", "fps": 25}):
            with self.assertRaises(ValueError):
                read_assembly_plan(wrong, self.folder)


if __name__ == "__main__":
    unittest.main()
