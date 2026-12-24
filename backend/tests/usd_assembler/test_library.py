"""The list of what is assembled: assets and decors, what they hold, wait for, and which uses which."""

from __future__ import annotations

import shutil
import unittest

from features.usd.asset_component import assemble_asset
from features.usd.decor_edit import create_decor, edit_decor
from features.usd_assembler.library import asset_usd, build_library, token_keys

from tests.usd._project import model, rig
from tests.usd._shot_project import ShotProjectTestCase


class LibraryTests(ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        self.publish_asset("lamp")

    def lamp(self):
        return build_library(self.project)["components"][0]

    def test_an_assembled_asset_is_listed(self):
        self.assertEqual([entry["name"] for entry in build_library(self.project)["components"]], ["lamp"])
        lamp = self.lamp()
        self.assertEqual((lamp["state"], lamp["waiting"]), ("ok", []))
        self.assertEqual(lamp["departments"], [{"department": "geometry", "version": "v001"}])
        self.assertEqual((lamp["type"], lamp["tokens"]), ("props", {"type": "props"}))
        self.assertTrue(lamp["live"].endswith("asset_lamp.usda"))

    def test_an_asset_that_is_not_assembled_is_left_out(self):
        shutil.rmtree(self.project / "assets" / "props" / "lamp" / "usd")
        self.assertEqual(build_library(self.project)["components"], [])

    def test_an_asset_that_waits_says_why(self):
        self.publish("model", model())
        self.publish("rig", rig())
        assemble_asset(self.project, "hero")
        self.publish("model", model(points=4))
        assemble_asset(self.project, "hero")
        hero = asset_usd(self.project, "hero")["component"]
        self.assertEqual(hero["state"], "waiting")
        self.assertTrue(hero["waiting"][0].startswith("skinPoints"), hero["waiting"])

    def test_a_decor_and_its_assets_name_each_other(self):
        create_decor(self.project, "street")
        edit_decor(self.project, "street", [{"op": "add", "asset": "lamp", "count": 2}])
        library = build_library(self.project)
        street = library["assemblies"][0]
        self.assertEqual((street["name"], street["type"], street["layout_version"]), ("street", "set", None))
        self.assertTrue(street["file"].endswith("set_street.usda"))
        self.assertEqual([copy["prim"] for copy in street["instances"]], ["/street/props/lamp01", "/street/props/lamp02"])
        self.assertEqual((street["instances"][0]["component"], street["broken"]), ("lamp", 0))
        self.assertEqual(library["components"][0]["used_by"], ["street"])
        self.assertEqual(library["token_keys"], ["type"])

        assembly = asset_usd(self.project, "street")["assembly"]
        self.assertEqual(assembly["name"], "street")
        self.assertNotIn("versions", assembly)    # a decor follows live
        self.assertIsNone(asset_usd(self.project, "street")["component"])
        self.assertEqual(asset_usd(self.project, "lamp")["used_by"], ["street"])

    def test_the_type_is_the_first_category(self):
        entries = [{"tokens": {"biome": "desert", "type": "props"}}, {"tokens": {}}, {}]
        self.assertEqual(token_keys(entries), ["type", "biome"])


if __name__ == "__main__":
    unittest.main()
