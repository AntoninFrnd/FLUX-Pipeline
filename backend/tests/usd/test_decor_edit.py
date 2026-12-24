"""A decor made and changed from FLUX, placed from the matrices of an open scene."""

from __future__ import annotations

import unittest

from core.tokens_store import load_tokens
from features.usd.asset_assembly import DecorCopy, assembly_state
from features.usd.decor_edit import create_decor, edit_decor, publish_dressing
from features.usd_assembler.library import build_library
from pxr import Sdf

from tests.usd._shot_project import ShotProjectTestCase


def at(x):
    return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, 0, 0, 1]


class DecorEditTests(ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        self.publish_asset("lamp")
        self.publish_asset("hero")
        create_decor(self.project, "street")
        self.edit(op="add", asset="lamp", count=2)
        self.entry = self.project / "assets" / "set" / "street" / "usd" / "set_street.usda"

    def edit(self, **operation):
        return edit_decor(self.project, "street", [operation])

    def names(self):
        return [copy.name for copy in assembly_state(self.project, "street").copies]

    def translation(self, name):
        prim = self.open(self.entry).GetPrimAtPath(f"/street/props/{name}")
        return prim.GetAttribute("xformOp:transform").Get().ExtractTranslation()[0]

    def test_a_new_decor_is_known_and_can_start_from_another(self):
        create_decor(self.project, "harbour", source="street")
        self.assertEqual(load_tokens(self.project)["name"]["harbour"], "set")
        self.assertEqual(len(assembly_state(self.project, "harbour").copies), 2)
        for wrong in ("street", "lamp", "bad_name", ""):
            with self.assertRaises(ValueError):
                create_decor(self.project, wrong)

    def test_copies_are_added_duplicated_renamed_and_removed(self):
        self.edit(op="duplicate", name="lamp01")
        self.assertEqual(self.names(), ["lamp01", "lamp02", "lamp03"])
        renamed = self.edit(op="rename", name="lamp03", new_name="entrance")
        self.assertIn("placement", renamed.warnings[0])
        self.edit(op="remove", name="lamp01")
        self.assertEqual(self.names(), ["entrance", "lamp02"])

    def test_relink_changes_the_asset(self):
        self.edit(op="relink", name="lamp02", asset="hero")
        self.assertEqual(assembly_state(self.project, "street").copies[1], DecorCopy("lamp02", "hero"))

    def test_a_wrong_operation_changes_nothing(self):
        before = self.entry.read_bytes()
        for operation in (
            {"op": "add", "asset": "nobody"},
            {"op": "add", "asset": "street"},
            {"op": "remove", "name": "ghost"},
            {"op": "rename", "name": "lamp01", "new_name": "lamp02"},
            {"op": "rename", "name": "lamp01", "new_name": "not a name"},
            {"op": "set_choice", "name": "lamp01", "set": "look", "choice": "red"},
            {"op": "explode"},
        ):
            with self.assertRaises(ValueError, msg=str(operation)):
                self.edit(**operation)
        self.assertEqual(self.entry.read_bytes(), before)

    def test_the_scene_places_the_copies(self):
        edit = publish_dressing(self.project, "street", {"|street|props|lamp01": at(5), "props/lamp02": at(-3)})
        self.assertEqual((edit.version, edit.warnings), ("v001", []))
        self.assertEqual((self.translation("lamp01"), self.translation("lamp02")), (5, -3))

        dressing = Sdf.Layer.OpenAsAnonymous(
            str(self.entry.parent / "layout" / "v001" / "demo_set_street_layout_v001.usda")
        )
        copy = dressing.GetPrimAtPath("/street/props/lamp01")
        self.assertEqual((copy.specifier, list(copy.attributes.keys())), (Sdf.SpecifierOver, ["xformOp:transform", "xformOpOrder"]))

        decor = build_library(self.project)["assemblies"][0]
        self.assertEqual((decor["name"], decor["layout_version"], decor["broken"]), ("street", "v001", 0))

    def test_what_does_not_fit_in_the_scene_is_said(self):
        edit = publish_dressing(self.project, "street", {"lamp01": at(1), "props/ghost": at(0)})
        self.assertEqual(len(edit.warnings), 2)
        for placements in ({"ghost": at(0)}, {"lamp01": [1, 2, 3]}):
            with self.assertRaises(ValueError):
                publish_dressing(self.project, "street", placements)
        versions = sorted(folder.name for folder in (self.entry.parent / "layout").glob("v*"))
        self.assertEqual(versions, ["v001"])


if __name__ == "__main__":
    unittest.main()
