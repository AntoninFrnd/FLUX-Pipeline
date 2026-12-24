"""The Assembly tab's route: each loaded department against live, and why an asset waits."""

from __future__ import annotations

import unittest
from unittest import mock

from core.publish_store import live_lock
from features.usd.asset_component import assemble_asset
from fastapi import FastAPI
from fastapi.testclient import TestClient
from flux_naming import layout
from routers import usd_assembly

from tests.usd._project import UsdProjectTestCase, look, model, rig


class AssemblyRouteTests(UsdProjectTestCase):
    def setUp(self):
        super().setUp()
        self.patch_router("project_exists", lambda name: name == "demo")
        self.patch_router("get_project_path", lambda _name: self.project)
        self.app = FastAPI()
        self.app.include_router(usd_assembly.router, prefix="/usd-assembly")
        self.client = TestClient(self.app)
        self.entities = mock.Mock()
        self.app.dependency_overrides[usd_assembly.registry.entities] = lambda: self.entities

    def patch_router(self, name, value):
        patch = mock.patch.object(usd_assembly, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def read(self, path="demo/asset/hero", status=200):
        response = self.client.get(f"/usd-assembly/{path}")
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def lines(self):
        return {line["department"]: (line["version"], line["live"], line["state"]) for line in self.read()["lines"]}

    def publish_hero(self):
        self.publish("model", model())
        self.publish("rig", rig())
        self.publish("look", look())
        assemble_asset(self.project, "hero")

    def test_nothing_published_gives_no_line(self):
        self.assertEqual(self.read(), {"files": [], "waiting": [], "lines": []})

    def test_published_but_not_assembled_is_missing(self):
        self.publish("model", model())
        self.assertEqual(self.lines(), {"geometry": (None, "v001", "missing")})

    def test_assembled_departments_are_current_even_after_a_new_publish(self):
        self.publish_hero()
        self.publish("look", look())
        self.assertEqual(self.lines()["geometry"], ("v001", "v001", "current"))
        self.assertEqual(self.lines()["look"], ("v002", "v002", "current"))
        self.assertEqual(len(self.read()["files"]), 2)

    def test_held_asset_is_outdated_and_says_why(self):
        self.publish_hero()
        self.publish("model", model(points=4))
        assemble_asset(self.project, "hero")
        self.assertEqual(self.lines()["geometry"], ("v001", "v002", "outdated"))
        self.assertTrue(self.read()["waiting"])

    def test_locked_department_is_pinned_and_carries_its_lock(self):
        self.publish_hero()
        slots = {"type": "char", "name": "hero", "step": "rig", "task": "rigging"}
        folder = layout.variant_dir(self.project, slots)
        live_lock.lock_live(folder, "demo_char_hero_rig_rigging_main", "v001", by="alex", reason="approved")
        line = next(line for line in self.read()["lines"] if line["department"] == "rig")
        self.assertEqual((line["state"], line["task"], line["variant"]), ("pinned", "rigging", "main"))
        self.assertEqual((line["lock"]["by"], line["lock"]["reason"]), ("alex", "approved"))
        self.assertNotIn("version", line["lock"])

    def test_unknown_asset_project_or_kind(self):
        self.read("demo/asset/nobody", status=404)
        self.read("other/asset/hero", status=404)
        self.read("demo/sequence/010", status=404)

    def test_shot_is_not_assembled_yet(self):
        answer = self.read("demo/shot/0010?parent=010")
        self.assertEqual((answer["lines"], answer["waiting"]), ([], ["notAssembled: the shot is not assembled yet"]))
        self.entities.get_entity.return_value = None
        self.read("demo/shot/0099?parent=010", status=404)


if __name__ == "__main__":
    unittest.main()
