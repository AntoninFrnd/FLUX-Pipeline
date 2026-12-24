"""The copy of a shot that the farm renders: it does not move, and it knows its camera."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from features.render import api as render_api
from features.usd.asset_component import assemble_asset
from features.usd.shot_farm import farm_settings, render_name
from features.usd.shot_render import choose_render_value
from flux_render.farm_scripts.flux_freeze_at_start import freeze
from pxr import Sdf, UsdRender, UsdUtils

from tests.usd._shot_project import SHOT, ShotProjectTestCase, camera, moved, x_of

HERO = "/assets/char/hero01"


class ShotFarmTests(ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        self.publish_asset("hero")
        assemble_asset(self.project, "hero")
        self.set_planning(shot_assets=("char/hero",), frame_start=1, frame_end=10)
        self.publish_shot(camera(35), "layout", "camera")
        self.publish_shot(moved(HERO, 5), "anim", "blocking", "hero01")

    def read_live(self, file):
        layers, _, unresolved = UsdUtils.ComputeAllDependencies(str(file))
        self.assertEqual(unresolved, [])
        return [layer.realPath for layer in layers if Path(layer.realPath).parent.name == "live"]

    def x(self, file):
        return x_of(self.open(Path(file)).GetPrimAtPath(HERO))

    def test_a_publish_does_not_reach_a_frozen_copy(self):
        result = render_api.freeze_shot(self.project, *SHOT, user="lea")
        self.assertEqual((result["version"], result["frozen"]), ("v001", True))
        self.assertEqual(self.read_live(result["usd"]), [])

        self.publish_shot(moved(HERO, 9), "anim", "blocking", "hero01")
        self.assertEqual(self.x(result["usd"]), 5)
        again = render_api.freeze_shot(self.project, *SHOT)
        self.assertEqual((again["version"], self.x(again["usd"])), ("v002", 9))

    def test_a_job_planned_for_later_is_frozen_when_it_starts(self):
        copy = render_api.live_shot(self.project, *SHOT)
        self.publish_shot(camera(50), "layout", "camera")
        output = self.root / "job" / "frozen.usda"
        output.parent.mkdir()
        started = freeze(copy["usd"], str(output))
        self.assertEqual(started["warnings"], [])
        self.publish_shot(camera(85), "layout", "camera")
        self.assertEqual(self.open(output).GetPrimAtPath("/cameras/main").GetAttribute("focalLength").Get(), 50)

    def test_the_copy_opens_after_the_project_moved(self):
        file = Path(render_api.freeze_shot(self.project, *SHOT)["usd"])
        moved_project = self.root / "elsewhere"
        shutil.copytree(self.project, moved_project)
        shutil.rmtree(self.project)
        self.assertEqual(self.x(moved_project / file.relative_to(self.project)), 5)

    def test_every_renderer_finds_the_camera_of_the_shot(self):
        file = Path(render_api.freeze_shot(self.project, *SHOT)["usd"])
        stage = self.open(file)
        for renderer in ("karma", "renderman"):
            path = farm_settings(file, renderer)
            settings = UsdRender.Settings(stage.GetPrimAtPath(path))
            self.assertEqual(settings.GetCameraRel().GetTargets(), [Sdf.Path("/cameras/main")])
        self.assertEqual(stage.GetMetadata("renderSettingsPrimPath"), "/Render/karma")
        self.assertEqual(farm_settings(file, "arnold"), "")
        self.assertEqual(render_name(self.project, *SHOT), "demo_sq010_sh0020")

    def test_a_choice_of_the_project_reaches_the_next_render(self):
        render_api.freeze_shot(self.project, *SHOT)
        choose_render_value(self.project, "engine", "xpu", by="lea", reason="")
        stage = self.open(Path(render_api.freeze_shot(self.project, *SHOT)["usd"]))
        delegate = stage.GetPrimAtPath("/Render/karma").GetAttribute("husk:default_delegate")
        self.assertEqual(delegate.Get(), "BRAY_HdKarmaXPU")

    def test_a_shot_without_a_camera_is_still_copied(self):
        shutil.rmtree(self.project / "shots/010/0020/layout")
        copy = render_api.freeze_shot(self.project, *SHOT)
        self.assertEqual(farm_settings(Path(copy["usd"]), "karma"), "")
        self.assertTrue(any("no camera" in warning for warning in copy["warnings"]))


if __name__ == "__main__":
    unittest.main()
