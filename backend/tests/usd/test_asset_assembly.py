"""The decor assembled in a project: the copies put in it, placed by the live set dressing."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from features.usd import _assembling, asset_assembly
from features.usd.asset_assembly import (
    AssemblyState,
    DecorCopy,
    assemble_assembly,
    assembly_state,
    set_assembly_copies,
)
from flux_usd import UsdFileError
from pxr import Sdf

from tests.usd._shot_project import ShotProjectTestCase, moved, point_count, x_of

STEM = "demo_set_street_assembly_main"
LAMPS = (DecorCopy("lamp01", "lamp"), DecorCopy("lamp02", "lamp"))


class DecorTestCase(ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        self.publish_asset("lamp")
        self.folder = self.project / "assets" / "set" / "street" / "usd" / "assembly" / "main"
        self.entry = self.folder / f"{STEM}.usda"

    def dress(self, x):
        return self.publish_product(moved("/street/props/lamp01", x), "layout", type="set", name="street")

    def lamp(self, name="lamp01"):
        return self.open(self.entry).GetPrimAtPath(f"/street/props/{name}")

    def dressing_path(self):
        stack = Sdf.Layer.OpenAsAnonymous(str(self.entry))
        return stack.subLayerPaths[0]


class ContentTests(DecorTestCase):
    def test_copies_are_placed_by_the_dressing(self):
        self.dress(5)
        report = set_assembly_copies(self.project, "street", LAMPS)
        self.assertEqual(report.files, [str(self.entry), str(self.folder / f"{STEM}_contents.usda")])
        self.assertEqual(self.codes(report), [])

        self.assertEqual(x_of(self.lamp()), 5)
        self.assertEqual(point_count(self.lamp("lamp02")), 3)
        self.assertEqual(self.dressing_path(), "../../layout/live/demo_set_street_layout_live.usda")
        state = assembly_state(self.project, "street")
        self.assertEqual(state, AssemblyState(LAMPS, {"dressing": "v001"}))

    def test_publishes_reach_the_decor_with_no_rebuild(self):
        self.dress(5)
        set_assembly_copies(self.project, "street", LAMPS)
        before = self.entry.read_bytes()

        self.dress(8)
        self.publish_asset("lamp", points=4)
        self.assertEqual((x_of(self.lamp()), point_count(self.lamp())), (8, 4))
        self.assertEqual(self.entry.read_bytes(), before)

    def test_assembling_again_keeps_the_copies(self):
        copies = (DecorCopy("lamp01", "lamp", {"model": "tall"}),)
        set_assembly_copies(self.project, "street", copies)
        self.assertEqual(self.codes(assemble_assembly(self.project, "street")), [("warning", "lostVariant")])
        self.assertEqual(assembly_state(self.project, "street").copies, copies)

    def test_decor_without_copies_is_not_written(self):
        self.dress(5)
        report = assemble_assembly(self.project, "street")
        self.assertEqual((report.files, self.codes(report)), ([], [("warning", "noCopies")]))
        self.assertIsNone(assembly_state(self.project, "street"))

    def test_asset_without_usd_is_left_out_then_comes_in(self):
        report = set_assembly_copies(self.project, "street", (*LAMPS, DecorCopy("hero01", "hero")))
        self.assertEqual(self.codes(report), [("warning", "notAssembled")])
        self.assertTrue(assembly_state(self.project, "street").waiting["hero01"].startswith("notAssembled: "))

        self.publish_asset("hero")
        self.assertEqual(self.codes(assemble_assembly(self.project, "street")), [])
        self.assertTrue(self.open(self.entry).GetPrimAtPath("/street/char/hero01"))
        self.assertEqual(assembly_state(self.project, "street").waiting, {})

    def test_decor_holds_another_decor_but_never_itself(self):
        set_assembly_copies(self.project, "street", LAMPS)
        report = set_assembly_copies(self.project, "town", (DecorCopy("street01", "street"),))
        self.assertTrue(self.open(report.files[0]).GetPrimAtPath("/town/set/street01/props/lamp01"))
        for name in ("street", "town"):
            with self.assertRaises(ValueError):
                set_assembly_copies(self.project, "street", (DecorCopy("inside01", name),))

    def test_wrong_requests_are_refused(self):
        with self.assertRaises(ValueError):
            assemble_assembly(self.project, "hero")
        with self.assertRaises(ValueError):
            set_assembly_copies(self.project, "street", (DecorCopy("ghost01", "ghost"),))
        with self.assertRaises(ValueError):
            set_assembly_copies(self.project, "street", (LAMPS[0], DecorCopy("lamp01", "hero")))


class ProblemTests(DecorTestCase):
    def test_broken_dressing_is_held_on_the_last_sound_one(self):
        self.dress(5)
        set_assembly_copies(self.project, "street", LAMPS)
        self.dress(8)
        next(self.folder.parents[1].glob("layout/v002/*")).unlink()

        self.assertIn(("blocking", "missingFile"), self.codes(assemble_assembly(self.project, "street")))
        self.assertIn("/v001/", self.dressing_path())
        self.assertEqual(x_of(self.lamp()), 5)
        self.assertTrue(assembly_state(self.project, "street").waiting["dressing"].startswith("missingFile: "))

        self.dress(9)
        self.assertEqual(self.codes(assemble_assembly(self.project, "street")), [])
        self.assertIn("/live/", self.dressing_path())
        self.assertEqual(x_of(self.lamp()), 9)

    def test_decor_that_lost_its_notes_is_not_overwritten(self):
        set_assembly_copies(self.project, "street", LAMPS)
        self.entry.write_text("#usda 1.0\n", encoding="utf-8")
        for call in (assemble_assembly, assembly_state):
            with self.assertRaises(UsdFileError):
                call(self.project, "street")
        self.assertEqual(self.entry.read_text(encoding="utf-8"), "#usda 1.0\n")

    def test_refused_file_keeps_the_decor_and_leaves_no_temporary_folder(self):
        set_assembly_copies(self.project, "street", LAMPS)
        before = self.entry.read_bytes()
        with (
            mock.patch.object(_assembling.os, "replace", side_effect=OSError("refused")),
            self.assertRaises(UsdFileError),
        ):
            assemble_assembly(self.project, "street")
        self.assertEqual(self.entry.read_bytes(), before)
        self.assertEqual(os.listdir(self.folder.parent), ["main"])

    def test_copies_changed_during_a_build_are_not_lost(self):
        set_assembly_copies(self.project, "street", LAMPS)
        build = asset_assembly.build_assembly
        late = [LAMPS[:1]]

        def build_while_somebody_edits(plan, folder):
            report = build(plan, folder)
            if late:
                set_assembly_copies(self.project, "street", late.pop())
            return report

        with mock.patch.object(asset_assembly, "build_assembly", build_while_somebody_edits):
            assemble_assembly(self.project, "street")
        self.assertEqual(assembly_state(self.project, "street").copies, LAMPS[:1])
        self.assertFalse(self.lamp("lamp02"))


if __name__ == "__main__":
    unittest.main()
