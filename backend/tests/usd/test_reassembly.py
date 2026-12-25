"""A publish, a lock or a new breakdown reaches the assembled files that read it, and no other."""

from __future__ import annotations

import copy
import unittest
from unittest import mock

from core.publish_store import live_lock
from core.publish_store.modif_log import read_logs
from features.production import api as production
from features.usd._shot_casting import find_changed_shots
from features.usd.asset_assembly import DecorCopy, assembly_state, set_assembly_copies
from features.usd.publish_hooks import after_usd_publish
from features.usd.reassembly import assembly_settings, not_followed, refresh_project, refresh_readers, refresh_shot
from features.usd.shot_assembly import assemble_shot, shot_state
from flux_naming import layout
from flux_naming.naming import build_filename, build_product_filename, get_base_name

from tests.usd._shot_project import SHOT, ShotProjectTestCase, layer, moved, x_of

HERO = "/assets/char/hero01"
SEQUENCE = {"project": "demo", "ep": None, "seq": "010"}


class ReassemblyTests(ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        self.publish_asset("hero")
        self.set_planning(shot_assets=["char/hero"])
        self.entry = layout.usd_entry_file(self.project, {"ep": None, "seq": SHOT[0], "shot": SHOT[1]})

    def shot_line(self, step="anim", task="blocking"):
        slots = {**SEQUENCE, "shot": SHOT[1], "is_shot": True, "step": step, "task": task, "variant": "main"}
        return layout.variant_dir(self.project, slots), get_base_name(build_filename(slots))

    def product_line(self, entity, product):
        base = get_base_name(build_product_filename(entity, product))
        return layout.product_dir(self.project, entity, product), base

    def refresh(self, line):
        report, problem = refresh_readers(*line)
        self.assertEqual(problem, "")
        return [] if report is None else report.files

    def test_shot_department(self):
        self.publish_shot(moved(HERO, 10), "anim", "blocking", "hero01")
        self.assertEqual(self.refresh(self.shot_line())[0], str(self.entry))
        self.assertEqual(x_of(self.open(self.entry).GetPrimAtPath(HERO)), 10)

    def test_step_that_no_shot_reads(self):
        self.assertEqual(self.refresh(self.shot_line("comp", "comp")), [])
        self.assertFalse(self.entry.parent.exists())

    def test_sequence_writes_only_the_shots_that_exist(self):
        self.publish_product(layer('def Scope "lights" {}', "lights"), "light", ep=None, seq="010")
        line = self.product_line(SEQUENCE, "light")
        self.assertEqual(self.refresh(line), [])
        self.assertFalse(self.entry.parent.exists())

        assemble_shot(self.project, *SHOT)
        self.assertEqual(self.refresh(line)[0], str(self.entry))
        self.assertIn("sequence/light", shot_state(self.project, *SHOT).versions)

    def test_dressing_of_a_decor(self):
        self.publish_asset("lamp")
        set_assembly_copies(self.project, "street", (DecorCopy("lamp01", "lamp"),))
        self.publish_product(moved("/street/props/lamp01", 4), "layout", type="set", name="street")
        files = self.refresh(self.product_line({"project": "demo", "type": "set", "name": "street"}, "layout"))
        self.assertEqual(x_of(self.open(files[0]).GetPrimAtPath("/street/props/lamp01")), 4)

    def test_first_model_reaches_the_decor_and_the_shot_that_waited(self):
        set_assembly_copies(self.project, "street", (DecorCopy("lamp01", "lamp"),))
        self.set_planning(shot_assets=["char/hero", "props/lamp", "set/street"])
        assemble_shot(self.project, *SHOT)
        self.assertEqual(set(shot_state(self.project, *SHOT).waiting), {"lamp01"})

        self.publish_asset("lamp")
        layout.usd_entry_file(self.project, {"type": "props", "name": "lamp"}).unlink()
        slots = {"project": "demo", "type": "props", "name": "lamp", "step": "geo", "task": "modeling"}
        slots["variant"] = "main"
        self.refresh((layout.variant_dir(self.project, slots), get_base_name(build_filename(slots))))
        self.assertEqual(assembly_state(self.project, "street").waiting, {})
        self.assertEqual(shot_state(self.project, *SHOT).waiting, {})

    def test_locked_version_is_the_one_shown(self):
        self.publish_shot(moved("/lights", 1), "light", "lighting")
        self.publish_shot(moved("/lights", 2), "light", "lighting")
        line = self.shot_line("light", "lighting")
        self.refresh(line)
        live_lock.lock_live(*line, "v001", by="lead", reason="approved", accept_missing=False)
        self.refresh(line)
        self.assertEqual(shot_state(self.project, *SHOT).versions["light/lighting/main"], "v001")

    def test_new_frame_rate_reaches_the_decors_and_the_shots(self):
        set_assembly_copies(self.project, "street", (DecorCopy("hero01", "hero"),))
        assemble_shot(self.project, *SHOT)
        previous = assembly_settings(self.project)
        config = {"fps": 30, "usd": {"meters_per_unit": 1.0, "up_axis": "Y"}}
        with mock.patch("features.usd._assembling.folder_manager.read_project_config", return_value=config):
            refresh_project(self.project, previous)
        decor = layout.usd_entry_file(self.project, {"type": "set", "name": "street"})
        for file in (decor, self.entry):
            with self.subTest(file=file.name):
                self.assertEqual(self.open(file).GetTimeCodesPerSecond(), 30)

    def test_step_added_to_the_project_reaches_the_shots(self):
        self.publish_shot(moved("/matte", 1), "matte", "paint")
        assemble_shot(self.project, *SHOT)
        previous = assembly_settings(self.project)
        self.assertNotIn("matte/paint/main", shot_state(self.project, *SHOT).versions)

        self.add_steps(matte="lighting")
        refresh_project(self.project, previous)
        self.assertEqual(shot_state(self.project, *SHOT).versions["matte/paint/main"], "v001")

        self.publish_shot(moved("/matte", 2), "matte", "paint")
        self.refresh(self.shot_line("matte", "paint"))
        self.assertEqual(shot_state(self.project, *SHOT).versions["matte/paint/main"], "v002")

    def test_problem_is_said_and_never_raised(self):
        report, problem = refresh_shot(self.project, "999", "0001")
        self.assertIn("unknown shot", not_followed(report, problem)[0])
        self.publish_shot(moved("/hero", 10), "anim", "blocking", "hero01")
        self.assertIn("misplaced", not_followed(*refresh_readers(*self.shot_line()))[0])

    def test_note_of_the_version_says_what_the_shot_does_not_show(self):
        file = self.publish_shot(moved("/hero", 10), "anim", "blocking", "hero01")
        folder, base = self.shot_line()
        after_usd_publish(folder, base, ".usd", file)
        after_usd_publish(folder, base, ".abc", folder / "v002" / f"{base}_v002.abc")
        notes = [entry["modification"] for entry in read_logs(folder)]
        self.assertTrue(any("misplaced" in note for note in notes), notes)
        self.assertIn("alembic", notes[-1])

    def test_only_the_shots_that_a_save_changed(self):
        before = production.load_production("demo")
        self.assertEqual(find_changed_shots(self.project, before, copy.deepcopy(before)), [])
        after = copy.deepcopy(before)
        after["shots"][0]["frame_end"] = 1060
        after["shots"].append({"id": "shot2", "seq_id": "seq1", "name": "0030", "frame_start": 1, "frame_end": 9})
        self.assertEqual(find_changed_shots(self.project, before, after), [SHOT])


if __name__ == "__main__":
    unittest.main()
