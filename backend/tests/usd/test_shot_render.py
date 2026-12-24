"""The render settings of a shot: three levels that keep only their changes, and where the images go."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from core.constants import JSON_PROJECT
from core.project_setup import setup_dir
from core.tokens_store import save_tokens
from features.usd.shot_assembly import assemble_shot
from features.usd.shot_render import assemble_render, choose_render_value, release_render_value, render_state
from flux_naming import layout
from flux_usd import AOVS, RENDER_SETTINGS, UsdFileError
from pxr import Sdf, Usd, UsdRender

from tests.usd._shot_project import SHOT, ShotProjectTestCase, camera

SEQUENCE, SHOT_NAME = SHOT
WHO = {"by": "Lea", "reason": "too slow"}
KEY = {"source": "C.*<L.'key'>", "source_type": "lpe", "data_type": "color3f", "pixel_format": "color3h"}


class ShotRenderTests(ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        self.tokens["shot"]["010/0030"] = {}
        self.assertTrue(save_tokens(self.project, self.tokens))
        self.publish_shot(camera(35), "layout", "camera")
        self.assertTrue(assemble_shot(self.project, *SHOT).files)

    def choose(self, key, value, **level):
        return choose_render_value(self.project, key, value, **WHO, **level)

    def choices(self):
        return render_state(self.project, *SHOT).choices

    def product(self, report):
        self.assertEqual([finding.message for finding in report.findings], [])
        stage = self.open(Path(report.files[0]))
        return UsdRender.Product(stage.GetPrimAtPath("/Render/Products/karma"))

    def test_the_camera_and_the_resolution_come_from_the_shot_and_the_project(self):
        config_file = setup_dir(self.project) / JSON_PROJECT
        config = json.loads(config_file.read_text(encoding="utf-8"))
        config_file.write_text(json.dumps({**config, "resolution": [2048, 858]}), encoding="utf-8")

        report = assemble_render(self.project, *SHOT)
        settings = UsdRender.Settings(self.open(Path(report.files[0])).GetPrimAtPath(RENDER_SETTINGS))
        self.assertEqual(tuple(settings.GetResolutionAttr().Get()), (2048, 858))
        self.assertEqual(settings.GetCameraRel().GetTargets(), [Sdf.Path("/cameras/main")])

        self.choose("resolution", [1024, 429])
        self.assertEqual(self.choices().settings.resolution, (1024, 429))

    def test_shot_stacks_its_render_settings(self):
        render = Path(assemble_render(self.project, *SHOT).files[0])
        entry = Path(assemble_shot(self.project, *SHOT).files[0])
        stack = Sdf.Layer.OpenAsAnonymous(str(entry))
        self.assertEqual(stack.subLayerPaths[0], f"./render/{render.name}")
        self.assertTrue(self.open(entry).GetPrimAtPath(RENDER_SETTINGS))

        render.write_text('#usda 1.0\ndef "Render" {', encoding="utf-8")
        report = assemble_shot(self.project, *SHOT)
        self.assertEqual([finding.where for finding in report.findings if finding.code == "unreadable"], [str(render)])
        self.assertFalse(self.open(entry).GetPrimAtPath(RENDER_SETTINGS))

    def test_an_aov_added_to_the_project_reaches_a_shot_with_its_own_choices(self):
        self.choose("aov/cryptoObject", False, sequence=SEQUENCE, shot=SHOT_NAME)
        self.choose("samples", 16, sequence=SEQUENCE)
        self.choose("aov/key", KEY)

        product = self.product(assemble_render(self.project, *SHOT))
        names = [path.name for path in product.GetOrderedVarsRel().GetTargets()]
        self.assertEqual(names, [*(name for name in AOVS if name != "cryptoObject"), "key"])

        state = render_state(self.project, *SHOT)
        kept = [list(level) for level in (state.project, state.sequence, state.shot)]
        self.assertEqual(kept, [["aov/key"], ["samples"], ["aov/cryptoObject"]])
        change = state.shot["aov/cryptoObject"]
        self.assertEqual((change.by, change.reason), ("Lea", "too slow"))
        self.assertEqual(state.choices.settings.samples, 16)

    def test_the_shot_wins_until_its_choice_is_released(self):
        self.choose("samples", 64)
        self.choose("samples", 8, sequence=SEQUENCE, shot=SHOT_NAME)
        self.assertEqual(self.choices().settings.samples, 8)
        release_render_value(self.project, "samples", sequence=SEQUENCE, shot=SHOT_NAME)
        self.assertEqual(self.choices().settings.samples, 64)
        release_render_value(self.project, "samples")
        self.assertEqual(self.choices().settings.samples, 128)

    def test_what_makes_no_sense_is_refused_and_not_kept(self):
        levels = ({}, {"sequence": SEQUENCE}, {"sequence": SEQUENCE, "shot": SHOT_NAME})
        for level in levels:
            for key, value in (("sampels", 4), ("samples", 0), ("aov/unknown", True), ("resolution", 12)):
                with self.subTest(level=level, key=key), self.assertRaises(ValueError):
                    self.choose(key, value, **level)
        for level in ({"sequence": "999"}, {"sequence": SEQUENCE, "shot": "999"}, {"shot": SHOT_NAME}):
            with self.subTest(level), self.assertRaises(ValueError):
                self.choose("samples", 4, **level)

        report = self.choose("camera", "/cameras/gone", sequence=SEQUENCE, shot=SHOT_NAME)
        self.assertEqual((report.files, self.codes(report)), ([], [("blocking", "noCamera")]))
        state = render_state(self.project, *SHOT)
        self.assertEqual((state.project, state.sequence, state.shot), ({}, {}, {}))

    def test_each_render_has_its_version(self):
        name = "demo_sq010_sh0020_render_render_main"
        folder = "shots/010/0020/render/render/main"
        for version in ("v001", "v002"):
            product = self.product(assemble_render(self.project, *SHOT))
            output = product.GetProductNameAttr().Get()
            self.assertEqual(output, f"$JOB/{folder}/{version}/{name}_{version}.$F4.exr")
            (self.project / folder / version).mkdir(parents=True)

    def test_a_shot_without_usd_waits(self):
        report = assemble_render(self.project, SEQUENCE, "0030")
        self.assertEqual((report.files, self.codes(report)), ([], [("blocking", "missingFile")]))

    def test_changes_that_cannot_be_read_are_never_written_over(self):
        file = Path(self.choose("samples", 64).files[0])
        file.write_text("not usd", encoding="utf-8")
        for call in (lambda: self.choose("samples", 4), lambda: assemble_render(self.project, *SHOT)):
            with self.assertRaises(UsdFileError):
                call()
        self.assertEqual(file.read_text(encoding="utf-8"), "not usd")

    def test_the_file_has_its_folder_and_leaves_the_shot_alone(self):
        self.publish_asset("hero")
        self.set_planning(shot_assets=["char/hero"])
        self.assertTrue(assemble_shot(self.project, *SHOT).files)
        usd = layout.shot_root(self.project, *SHOT) / "usd"
        before = {file: file.read_bytes() for file in usd.rglob("*.usda")}
        self.assertTrue(list((usd / "casting").iterdir()))

        entry = Path(assemble_render(self.project, *SHOT).files[0])
        self.assertEqual(entry, usd / "render" / "demo_sq010_sh0020_render.usda")
        after = {file: file.read_bytes() for file in usd.rglob("*") if file.is_file()}
        self.assertEqual(after, {**before, entry: entry.read_bytes()})
        # No path in it: the file stays right when the project moves.
        self.assertEqual(list(Sdf.Layer.FindOrOpen(str(entry)).GetCompositionAssetDependencies()), [])
        self.assertIsNotNone(Usd.Stage.Open(str(entry)))


if __name__ == "__main__":
    unittest.main()
