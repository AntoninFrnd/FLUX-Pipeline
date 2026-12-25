"""The shot assembled in a project: its casting, the live publishes, and the versions chosen for it."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from features.usd import shot_assembly
from features.usd.asset_assembly import DecorCopy, set_assembly_copies
from features.usd.shot_assembly import (
    ShotState,
    assemble_shot,
    choose_shot_version,
    release_shot_version,
    shot_state,
)
from flux_usd import UsdFileError
from pxr import Sdf

from tests.usd._shot_project import SHOT, ShotProjectTestCase, camera, layer, moved, point_count, x_of

STEM = "shot_010_0020"
HERO = "/assets/char/hero01"
LAMP = "/assets/props/lamp01"
POLISH = "anim/polish/main/hero01"
BLOCKING = "anim/blocking/main/hero01"


class ShotTestCase(ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        for name in ("hero", "lamp"):
            self.publish_asset(name)
        self.set_planning(shot_assets=["char/hero", "props/lamp"])
        self.folder = self.project / "shots" / "010" / "0020" / "usd"
        self.entry = self.folder / f"{STEM}.usda"

    def animate(self, x, task="blocking", path=HERO, variant="main"):
        return self.publish_shot(moved(path, x), "anim", task, path.rsplit("/", 1)[-1], variant)

    def assemble(self):
        """The problems, once the shot is written."""
        report = assemble_shot(self.project, *SHOT)
        self.assertEqual(report.files[:1], [str(self.entry)])
        return self.codes(report)

    def choose(self, line, version):
        report = choose_shot_version(self.project, *SHOT, line, version, by="lead", reason="approved")
        self.assertEqual(report.files[:1], [str(self.entry)])
        return self.codes(report)

    def state(self):
        return shot_state(self.project, *SHOT)

    def prim(self, path):
        return self.open(self.entry).GetPrimAtPath(path)

    def x(self, path=HERO):
        return x_of(self.prim(path))

    def layers(self, name=STEM):
        """The files that a layer of the shot stacks, the strongest first."""
        stack = Sdf.Layer.OpenAsAnonymous(str(self.folder / f"{name}.usda"))
        return list(stack.subLayerPaths)


class WholeShotTests(ShotTestCase):
    def publish_everything(self):
        set_assembly_copies(self.project, "street", (DecorCopy("lamp01", "lamp"),))
        self.set_planning(shot_assets=["char/hero", "props/lamp", "set/street"])
        self.publish_shot(camera(35), "layout", "camera")
        self.publish_shot(moved(HERO, 1), "layout", "layout")
        self.animate(10)
        self.animate(20, path=LAMP)

    def test_every_department_is_in_the_shot_in_order(self):
        self.publish_everything()
        self.assertEqual(self.assemble(), [])

        stage = self.open(self.entry)
        self.assertEqual((stage.GetStartTimeCode(), stage.GetEndTimeCode()), (1001, 1050))
        self.assertEqual(stage.GetFramesPerSecond(), 25)
        self.assertEqual(stage.GetPrimAtPath("/cameras/main").GetAttribute("focalLength").Get(), 35)
        self.assertTrue(stage.GetPrimAtPath("/sets/street/props/lamp01"))
        # The animation wins over the layout.
        self.assertEqual((x_of(stage.GetPrimAtPath(HERO)), x_of(stage.GetPrimAtPath(LAMP))), (10, 20))
        self.assertEqual(point_count(stage.GetPrimAtPath(HERO)), 3)

        self.assertEqual(
            self.layers(),
            [
                "./animation.usda",
                "../layout/camera/main/live/demo_sq010_sh0020_layout_camera_main_live.usd",
                "../layout/layout/main/live/demo_sq010_sh0020_layout_layout_main_live.usd",
                "./casting.usda",
            ],
        )
        blocking = "../anim/blocking/main/live/demo_sq010_sh0020_anim_blocking_main_live"
        self.assertEqual(self.layers("animation"), [f"{blocking}_hero01.usd", f"{blocking}_lamp01.usd"])
        for file in self.folder.glob("*.usda"):
            self.assertNotIn(self.root.as_posix(), file.read_text(encoding="utf-8"))

    def test_step_of_the_project_sits_right_under_its_department(self):
        self.publish_everything()
        self.publish_shot(moved(HERO, 99), "light", "lighting")
        self.publish_shot(moved(HERO, 5), "matte", "paint")
        self.publish_shot(moved(HERO, 6), "previz", "block")
        self.publish_shot(moved(HERO, 7), "animation", "extra")
        self.add_steps(matte="lighting", previz="layout", animation="animation")
        self.assertEqual(self.assemble(), [])
        steps = [path.split("/")[1] for path in self.layers()]
        expected = ["light", "matte", "animation.usda", "animation", "layout", "layout", "previz", "casting.usda"]
        self.assertEqual(steps, expected)

    def test_casting_folder_holds_one_file_per_asset(self):
        set_assembly_copies(self.project, "street", (DecorCopy("lamp01", "lamp"),))
        self.set_planning(shot_assets=[("char/hero", 3), "props/lamp", "set/street"])
        self.assemble()
        casting = self.folder / "casting"
        self.assertEqual(sorted(os.listdir(casting)), ["asset_hero.usda", "asset_lamp.usda", "set_street.usda"])
        hero = Sdf.Layer.OpenAsAnonymous(str(casting / "asset_hero.usda"))
        self.assertEqual(list(hero.GetExternalReferences()), ["../../../../../assets/char/hero/usd/asset_hero.usda"])
        for number in (1, 2, 3):
            self.assertEqual(point_count(self.prim(f"/assets/char/hero0{number}")), 3)

        self.set_planning(shot_assets=["char/hero"])
        self.assemble()
        self.assertEqual(os.listdir(casting), ["asset_hero.usda"])

    def test_shot_says_what_it_loads(self):
        self.publish_everything()
        self.assertIsNone(self.state())
        self.assemble()
        versions = {
            "layout/camera/main": "v001",
            "layout/layout/main": "v001",
            BLOCKING: "v001",
            # One line of versions for the task, one live version per element.
            "anim/blocking/main/lamp01": "v002",
        }
        self.assertEqual(self.state(), ShotState(versions))

    def test_publishes_reach_the_shot_with_no_rebuild(self):
        self.publish_everything()
        self.assemble()
        before = self.entry.read_bytes()
        self.publish_asset("hero", points=4)
        self.animate(11)
        self.assertEqual((point_count(self.prim(HERO)), self.x(), self.x(LAMP)), (4, 11, 20))
        self.assertEqual(self.entry.read_bytes(), before)

    def test_unknown_shot_is_refused(self):
        with self.assertRaises(ValueError):
            assemble_shot(self.project, "010", "9999")


class TaskTests(ShotTestCase):
    def test_most_advanced_task_replaces_the_others_for_each_element(self):
        self.animate(20, "polish")
        self.animate(10)
        self.animate(15, path=LAMP)
        self.assertEqual(self.assemble(), [])
        self.assertEqual(set(self.state().versions), {POLISH, "anim/blocking/main/lamp01"})
        self.assertEqual((self.x(), self.x(LAMP)), (20, 15))

    def test_test_variant_is_never_taken_by_itself(self):
        self.animate(10)
        self.animate(99, variant="test")
        self.assemble()
        self.assertEqual(self.x(), 10)
        self.choose("anim/blocking/test/hero01", "live")
        self.assertEqual(self.x(), 99)

    def test_effects_of_every_task_add_up(self):
        def effect(name):
            return layer(f'def Scope "fx" {{\ndef Xform "{name}" {{\ndef Sphere "ball" {{}}\n}}\n}}', "fx")

        self.publish_shot(effect("smoke01"), "fx", "fx", "smoke01")
        self.publish_shot(effect("spark01"), "fx", "sparks", "spark01")
        self.assertEqual(self.assemble(), [])
        self.assertTrue(self.prim("/fx/smoke01/ball") and self.prim("/fx/spark01/ball"))

    def test_a_department_may_publish_a_light_of_its_own(self) -> None:
        body = 'def Scope "fx" {\ndef Xform "boom01" {\ndef Sphere "ball" {}\n}\n}\ndef Scope "lights" {\ndef SphereLight "%s" {}\n}'
        self.publish_shot(layer(body % "flash", "fx"), "fx", "fx", "boom01")
        self.publish_shot(layer('def Scope "lights" {\ndef SphereLight "glow" {}\n}', "fx"), "fx", "glow", "glow")
        self.assemble()
        self.assertTrue(self.prim("/fx/boom01/ball") and self.prim("/lights/flash"))
        self.assertTrue(self.prim("/lights/glow"))

    def test_the_render_moves_a_light_and_adds_one(self) -> None:
        key = 'def Scope "lights" {\n%s SphereLight "key" {\nfloat inputs:intensity = %d\n}\n%s}'
        self.publish_shot(layer(key % ("def", 1, ""), "light"), "lighting", "lighting")
        self.publish_shot(layer(key % ("over", 7, 'def SphereLight "rim" {}\n'), "render"), "render", "render")
        self.assemble()
        self.assertEqual(self.prim("/lights/key").GetAttribute("inputs:intensity").Get(), 7)
        self.assertTrue(self.prim("/lights/rim"))

    def test_element_inside_a_decor(self):
        set_assembly_copies(self.project, "street", (DecorCopy("lamp01", "lamp"),))
        self.set_planning(shot_assets=["set/street"])
        path = "/sets/street/props/lamp01"
        self.publish_shot(moved(path, 7), "anim", "blocking", "streetLamp01")
        self.assertEqual(self.assemble(), [])
        self.assertEqual(self.x(path), 7)


class ChoiceTests(ShotTestCase):
    def setUp(self):
        super().setUp()
        self.animate(10)
        self.animate(11)
        self.animate(20, path=LAMP)

    def test_frozen_version_does_not_move(self):
        self.assertEqual(self.choose(BLOCKING, "v001"), [])
        self.animate(12)
        self.assertEqual(self.x(), 10)
        self.assertEqual(self.assemble(), [])
        self.assertEqual((self.x(), self.x(LAMP)), (10, 20))
        self.assertIn("/v001/", self.layers("animation")[0])
        self.assertIn("/live/", self.layers("animation")[1])

    def test_shot_remembers_who_chose_and_why(self):
        self.choose(BLOCKING, "v001")
        self.assemble()
        choice = self.state().chosen[BLOCKING]
        self.assertEqual((choice.version, choice.by, choice.reason), ("v001", "lead", "approved"))
        self.assertEqual(self.state().versions[BLOCKING], "v001")

    def test_released_version_follows_live_again(self):
        self.choose(BLOCKING, "v001")
        release_shot_version(self.project, *SHOT, BLOCKING)
        self.assertEqual((self.x(), self.state().chosen), (11, {}))

    def test_chosen_task_wins_over_a_more_advanced_one(self):
        self.animate(30, "polish")
        self.choose(BLOCKING, "live")
        self.assertEqual(self.x(), 11)
        self.choose(POLISH, "live")
        self.assertEqual((self.x(), list(self.state().chosen)), (30, [POLISH]))

    def test_wrong_choices_are_refused(self):
        self.assemble()
        for line, version in ((POLISH, "v001"), (BLOCKING, "v009"), (BLOCKING, "v003")):
            with self.assertRaises(ValueError):
                self.choose(line, version)
        self.assertEqual(self.state().chosen, {})

    def test_chosen_version_that_is_gone_is_said(self):
        self.choose(BLOCKING, "v001")
        next(self.project.glob("shots/010/0020/anim/blocking/main/v001/*")).unlink()
        self.assertEqual(self.assemble(), [("warning", "versionGone")])
        self.assertEqual(self.x(), 11)
        self.assertIn(BLOCKING, self.state().chosen)
        self.assertIn(BLOCKING, self.state().waiting)

    def test_choice_made_during_a_build_is_not_lost(self):
        self.assemble()
        build = shot_assembly.build_shot
        late = ["v001"]

        def build_while_somebody_chooses(plan, folder):
            report = build(plan, folder)
            if late:
                self.choose(BLOCKING, late.pop())
            return report

        with mock.patch.object(shot_assembly, "build_shot", build_while_somebody_chooses):
            self.assemble()
        self.assertEqual((self.x(), list(self.state().chosen)), (10, [BLOCKING]))


class CastingTests(ShotTestCase):
    def test_shot_adds_its_assets_to_those_of_the_sequence(self):
        self.set_planning([("props/lamp", 2)], ["char/hero", "props/lamp"])
        self.assertEqual(self.assemble(), [])
        stage = self.open(self.entry)
        lamps = [str(lamp.GetPath()) for lamp in stage.GetPrimAtPath("/assets/props").GetChildren()]
        self.assertEqual(lamps, [LAMP, "/assets/props/lamp02"])
        self.assertTrue(stage.GetPrimAtPath(HERO))

    def test_sequence_decor_comes_from_its_product_once_published(self):
        set_assembly_copies(self.project, "street", (DecorCopy("lamp01", "lamp"),))
        self.set_planning(["set/street"], ["char/hero"])
        self.assemble()
        self.assertTrue(self.prim("/sets/street/props/lamp01"))

        decor = layer('def Scope "sets" {\ndef Xform "street" {\ndef Xform "fromSequence" {}\n}\n}', "sets")
        self.publish_product(decor, "layout", ep=None, seq="010")
        self.publish_product(layer('def Scope "lights" {}', "lights"), "light", ep=None, seq="010")
        self.assemble()
        self.assertEqual([child.GetName() for child in self.prim("/sets/street").GetChildren()], ["fromSequence"])
        self.assertEqual([path.split("/")[-3] for path in self.layers()[-2:]], ["light", "layout"])

        self.set_planning(["set/street"], ["char/hero"], inherit_assets=False)
        self.assemble()
        self.assertFalse(self.prim("/sets/street"))
        self.assertTrue(self.prim("/lights"))

    def test_every_department_of_the_sequence_reaches_the_shot(self):
        self.set_planning(["props/lamp"], ["char/hero"])
        sequence = {"ep": None, "seq": "010"}
        self.publish_product(moved(HERO, 1), "anim", "hero01", **sequence)
        self.publish_product(moved(LAMP, 2), "anim", "lamp01", **sequence)
        smoke = layer('def Scope "fx" {\ndef Sphere "smoke01" {}\n}', "fx")
        self.publish_product(smoke, "fx", "smoke01", **sequence)
        self.assertEqual(self.assemble(), [])
        self.assertEqual((self.x(), self.x(LAMP)), (1, 2))
        self.assertTrue(self.prim("/fx/smoke01"))

        # The shot wins over its sequence, by its animation and even by its layout.
        self.animate(10)
        self.publish_shot(moved(LAMP, 20), "layout", "layout")
        self.assertEqual(self.assemble(), [])
        self.assertEqual((self.x(), self.x(LAMP)), (10, 20))
        self.assertNotIn("sequence/anim/hero01", self.state().versions)

        self.set_planning(["props/lamp"], ["char/hero"], inherit_assets=False)
        self.assemble()
        self.assertFalse(self.prim("/fx/smoke01"))

    def test_one_file_may_hold_every_element(self):
        self.publish_shot(moved(LAMP, 5), "anim", "blocking")
        self.assertEqual(self.assemble(), [])
        self.assertEqual(self.x(LAMP), 5)
        self.animate(20, "polish", LAMP)
        self.assertEqual(self.assemble(), [])
        self.assertEqual(self.x(LAMP), 20)

    def test_alembic_alone_is_said(self):
        folder = self.project / "shots/010/0020/anim/blocking/main/live"
        folder.mkdir(parents=True)
        (folder / "demo_sq010_sh0020_anim_blocking_main_live.abc").write_bytes(b"abc")
        self.assertEqual(self.assemble(), [("warning", "alembicOnly")])
        self.animate(10)
        self.assertEqual(self.assemble(), [])

    def test_asset_without_usd_is_left_out(self):
        self.set_planning(shot_assets=["char/hero", "set/town"])
        self.assertEqual(self.assemble(), [("warning", "notAssembled")])
        self.assertIn("town", self.state().waiting)

    def test_shot_without_frames_takes_those_of_the_animation(self):
        self.set_planning(shot_assets=["char/hero"], frame_start=None)
        self.animate(10)
        self.assertEqual(self.assemble(), [("warning", "noFrameRange")])
        self.assertEqual(self.open(self.entry).GetEndTimeCode(), 1040)


class ProblemTests(ShotTestCase):
    def break_version(self, task, version):
        for file in self.project.glob(f"shots/010/0020/anim/{task}/main/{version}/*"):
            file.write_bytes(b"not usd")

    def test_broken_file_is_held_alone(self):
        self.animate(10)
        self.animate(20, path=LAMP)
        self.assemble()
        self.animate(11)
        self.animate(21, path=LAMP)
        self.break_version("blocking", "v003")

        self.assertEqual(self.assemble()[0][0], "blocking")
        self.assertEqual((self.x(), self.x(LAMP)), (10, 21))
        self.assertEqual(list(self.state().waiting), [BLOCKING])
        self.animate(12)
        self.assertEqual((self.assemble(), self.x(), self.state().waiting), ([], 12, {}))

    def test_broken_first_polish_leaves_the_blocking(self):
        self.animate(10)
        self.animate(30, "polish")
        self.break_version("polish", "v001")
        self.assertEqual(self.assemble()[0][0], "blocking")
        self.assertEqual(self.x(), 10)

    def test_element_at_a_wrong_place_is_left_out(self):
        self.publish_shot(moved("/hero", 10), "anim", "blocking", "hero01")
        self.assertEqual(self.assemble(), [("blocking", "misplaced")])
        self.assertEqual(self.state().versions, {})

    def test_shot_that_lost_its_notes_is_not_overwritten(self):
        self.assemble()
        self.entry.write_text("#usda 1.0\n", encoding="utf-8")
        with self.assertRaises(UsdFileError):
            assemble_shot(self.project, *SHOT)


if __name__ == "__main__":
    unittest.main()
