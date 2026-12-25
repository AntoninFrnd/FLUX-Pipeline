"""The animation of one element of a shot, published as USD: its file, its number, then the shot is assembled again."""

from __future__ import annotations

import unittest
from unittest import mock

import providers  # noqa: F401  (flux_contracts on sys.path)
from features.publisher.api import SceneExport, UsdPublishRequest, publish_usd_department
from features.usd.asset_assembly import DecorCopy, set_assembly_copies
from features.usd.shot_elements import find_cast_elements
from features.usd.shot_assembly import choose_shot_version
from flux_naming import layout
from flux_naming.naming import build_filename, get_base_name

from tests.usd._shot_project import SHOT, ShotProjectTestCase, layer


def animated_root(x):
    """What the software exports: the character under its own name, moved, with the times of its keys."""
    text = f'def Xform "hero" {{\ndouble3 xformOp:translate.timeSamples = {{ 1000: ({x}, 0, 0), 1051: ({x}, 0, 0) }}\n'
    text += 'uniform token[] xformOpOrder = ["xformOp:translate"]\n}'
    return layer(text, "hero", "startTimeCode = 1000\nendTimeCode = 1051\n")


class UsdShotPublishTests(ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        journal = mock.patch("features.publisher.api.log_publish")
        self.journal = journal.start()
        self.addCleanup(journal.stop)
        self.publish_asset("hero")
        self.set_planning(shot_assets=[("char/hero", 2)])

    def publish(self, department, text, **fields):
        if department != "anim":
            return super().publish(department, text)

        def export(file):
            file.write_text(text, encoding="utf-8")
            return SceneExport([], [])

        task, variant = fields.pop("task", "blocking"), fields.pop("variant", "main")
        slots = {"project": "demo", "ep": None, "seq": SHOT[0], "shot": SHOT[1], "is_shot": True}
        slots.update(step="anim", task=task, variant=variant)
        values = {"filename": get_base_name(build_filename(slots)), "element": "hero01", **fields}
        request = UsdPublishRequest(self.project, "demo", department="anim", user="tester", **values)
        return publish_usd_department(request, export)

    def x_in_shot(self, element):
        file = layout.usd_entry_file(self.project, {"seq": SHOT[0], "shot": SHOT[1], "is_shot": True, "ep": None})
        moved = self.open(file).GetPrimAtPath(f"/assets/char/{element}").GetAttribute("xformOp:translate")
        return round(moved.Get(1001)[0], 6)

    def test_elements_are_the_copies_of_the_breakdown(self):
        set_assembly_copies(self.project, "street", ())
        self.set_planning(shot_assets=[("char/hero", 2), "set/street", "props/lamp"])
        elements = find_cast_elements(self.project, *SHOT)
        found = [(element.name, element.asset, element.prim) for element in elements]
        self.assertEqual(
            found, [("hero01", "hero", "/assets/char/hero01"), ("hero02", "hero", "/assets/char/hero02")]
        )

    def test_one_lamp_of_a_decor_moves_alone(self):
        self.publish_asset("lamp")
        set_assembly_copies(self.project, "street", (DecorCopy("lamp01", "lamp"), DecorCopy("lamp02", "lamp")))
        self.set_planning(shot_assets=["set/street"])
        elements = find_cast_elements(self.project, *SHOT)
        self.assertEqual([element.name for element in elements], ["streetLamp01", "streetLamp02"])
        self.assertEqual((elements[0].prim, elements[0].decor), ("/sets/street/props/lamp01", "street"))

        text = animated_root(5).replace("hero", "lamp")
        result = self.publish("anim", text, element="streetLamp01")
        self.assertEqual((result.problem, result.warnings), ("", []))
        shot = self.open(layout.usd_entry_file(self.project, {"seq": SHOT[0], "shot": SHOT[1], "ep": None}))
        moved = shot.GetPrimAtPath("/sets/street/props/lamp01").GetAttribute("xformOp:translate")
        self.assertAlmostEqual(moved.Get(1001)[0], 5)
        still = shot.GetPrimAtPath("/sets/street/props/lamp02").GetAttribute("xformOp:translate")
        self.assertFalse(still.GetTimeSamples())

    def test_animation_moves_its_copy_only(self):
        result = self.publish("anim", animated_root(5))
        self.assertEqual((result.version, result.problem, result.warnings), ("v001", "", []))
        self.assertTrue(result.file.name.endswith("_v001_hero01.usd"), result.file.name)
        self.assertTrue(result.asset.files)
        self.publish("anim", animated_root(7), element="hero02")
        self.assertEqual((self.x_in_shot("hero01"), self.x_in_shot("hero02")), (5, 7))

    def test_elements_of_a_task_share_its_numbers(self):
        self.publish("anim", animated_root(5))
        self.publish("anim", animated_root(7), element="hero02")
        third = self.publish("anim", animated_root(6))
        self.assertEqual(third.version, "v003")
        live = sorted(path.name[-11:] for path in (third.file.parent.parent / "live").glob("*.usd"))
        self.assertEqual(live, ["_hero01.usd", "_hero02.usd"])
        self.assertEqual((self.x_in_shot("hero01"), self.x_in_shot("hero02")), (6, 7))
        self.assertIn("_v003_hero01.usd", self.journal.call_args.args[1])

    def test_earlier_task_says_that_the_shot_shows_another_one(self):
        self.publish("anim", animated_root(9), task="polish")
        late = self.publish("anim", animated_root(5))
        self.assertIn("anim/polish/main/hero01", late.warnings[-1])
        self.assertEqual(self.x_in_shot("hero01"), 9)

    def test_chosen_version_says_that_the_shot_stays_on_it(self):
        self.publish("anim", animated_root(5))
        choose_shot_version(self.project, *SHOT, "anim/blocking/main/hero01", "v001", by="tester", reason="approved")
        late = self.publish("anim", animated_root(9))
        self.assertIn("anim/blocking/main/hero01 v001", late.warnings[-1])
        self.assertEqual(self.x_in_shot("hero01"), 5)

    def test_other_variant_says_that_the_shot_leaves_it(self):
        result = self.publish("anim", animated_root(5), variant="alt")
        self.assertIn("rien", result.warnings[-1])

    def test_element_out_of_the_breakdown_is_refused(self):
        for element in ("", "hero03"):
            with self.subTest(element=element), self.assertRaisesRegex(ValueError, "hero01, hero02"):
                self.publish("anim", animated_root(5), element=element)


if __name__ == "__main__":
    unittest.main()
