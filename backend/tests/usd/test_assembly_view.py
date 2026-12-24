"""The Assembly tab's route: each loaded department against live, and why an asset waits."""

from __future__ import annotations

import unittest
from unittest import mock

from core.publish_store import live_lock
from features.usd.asset_component import assemble_asset
from features.usd.decor_edit import create_decor, edit_decor, publish_dressing
from features.usd.reassembly import refresh_shot
from fastapi import FastAPI
from fastapi.testclient import TestClient
from flux_naming import layout
from routers import usd_assembly

from tests.usd._project import look, model, rig
from tests.usd._shot_project import SHOT, ShotProjectTestCase, camera, moved, x_of

HERO = "/assets/char/hero01"
IN_SHOT = "demo/shot/0020"
BLOCKING = "anim/blocking/main/hero01"
POLISH = "anim/polish/main/hero01"


class AssemblyTestCase(ShotProjectTestCase):
    def set_role(self, allowed):
        for name in ("may_act", "can"):
            patch = mock.patch.object(usd_assembly.roles, name, lambda *_args: allowed)
            patch.start()
            self.addCleanup(patch.stop)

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


class AssetTests(AssemblyTestCase):
    def publish_hero(self):
        self.publish("model", model())
        self.publish("rig", rig())
        self.publish("look", look())
        assemble_asset(self.project, "hero")

    def test_nothing_published_gives_no_line(self):
        self.assertEqual(self.read(), {"files": [], "waiting": [], "lines": [], "assets": {}})

    def test_published_but_not_assembled_is_missing(self):
        self.publish("model", model())
        self.assertEqual(self.lines(), {"geometry": (None, "v001", "missing")})

    def test_assembled_departments_are_current_even_after_a_new_publish(self):
        self.publish_hero()
        self.publish("look", look())
        self.assertEqual(self.lines()["geometry"], ("v001", "v001", "current"))
        self.assertEqual(self.lines()["look"], ("v002", "v002", "current"))
        self.assertEqual(len(self.read()["files"]), 5)

    def test_held_asset_is_outdated_and_says_why(self):
        self.publish_hero()
        self.publish("model", model(points=4))
        assemble_asset(self.project, "hero")
        self.assertEqual(self.lines()["geometry"], ("v001", "v002", "outdated"))
        self.assertTrue(self.read()["waiting"])

    def test_held_asset_shows_the_live_versions_when_somebody_decides_it(self):
        self.publish_hero()
        self.publish("model", model(points=4))
        assemble_asset(self.project, "hero")
        address = "/usd-assembly/demo/asset/hero/use-live"
        self.set_role(False)
        self.assertEqual(self.client.post(address).status_code, 403)
        self.assertEqual(self.lines()["geometry"][2], "outdated")

        self.set_role(True)
        response = self.client.post(address)
        self.assertEqual((response.status_code, response.json()["waiting"]), (200, []), response.text)
        self.assertEqual(self.lines()["geometry"], ("v002", "v002", "current"))

        self.publish("look", look())
        assemble_asset(self.project, "hero")
        self.assertEqual(self.lines()["geometry"], ("v002", "v002", "current"))
        self.assertEqual(self.lines()["look"][2], "outdated")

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

    def test_a_decor_says_its_dressing_and_what_it_holds(self):
        self.publish_asset("lamp")
        create_decor(self.project, "street")
        edit_decor(self.project, "street", [{"op": "add", "asset": "lamp", "count": 2}, {"op": "add", "asset": "hero"}])
        identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        publish_dressing(self.project, "street", {"lamp01": identity})
        street = self.read("demo/asset/street")
        self.assertEqual(street["assets"], {"hero": 1, "lamp": 2})
        self.assertEqual([(line["key"], line["version"], line["state"]) for line in street["lines"]], [("dressing", "v001", "current")])
        self.assertEqual([(problem["where"], problem["code"]) for problem in street["waiting"]], [("hero01", "notAssembled")])


class ShotTests(AssemblyTestCase):
    def setUp(self):
        super().setUp()
        self.publish_asset("hero")
        self.set_planning(shot_assets=("char/hero",))
        self.publish_shot(camera(35), "layout", "camera")
        self.publish_shot(moved(HERO, 5), "anim", "blocking", "hero01")
        self.publish_shot(moved(HERO, 7), "anim", "blocking", "hero01")
        refresh_shot(self.project, *SHOT)
        self.set_role(True)
        user = mock.patch.object(usd_assembly.config, "get_current_user", lambda: "lea")
        user.start()
        self.addCleanup(user.stop)

    def shot(self):
        return self.read(f"{IN_SHOT}?parent=010")

    def states(self):
        return {line["key"]: (line["version"], line["state"]) for line in self.shot()["lines"]}

    def choose(self, line, version, reason="director's note", status=200):
        body = {"line": line, "version": version, "reason": reason}
        response = self.client.post(f"/usd-assembly/{IN_SHOT}/choice?parent=010", json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def hero_x(self):
        return x_of(self.open(self.project / "shots/010/0020/usd/shot_010_0020.usda").GetPrimAtPath(HERO))

    def test_a_shot_says_what_it_loads(self):
        shot = self.shot()
        self.assertEqual((shot["assets"], shot["waiting"]), ({"hero": 1}, []))
        self.assertEqual(self.states(), {"layout/camera/main": ("v001", "current"), BLOCKING: ("v002", "current")})
        line = next(line for line in shot["lines"] if line["key"] == BLOCKING)
        self.assertEqual((line["element"], line["task"], line["versions"]), ("hero01", "blocking", ["v002", "v001"]))
        self.assertTrue(shot["files"][0].endswith("shot_010_0020.usda"))

    def test_a_version_is_chosen_then_released(self):
        view = self.choose(BLOCKING, "v001")
        line = next(line for line in view["lines"] if line["key"] == BLOCKING)
        self.assertEqual((line["version"], line["state"]), ("v001", "chosen"))
        self.assertEqual((line["choice"]["by"], line["choice"]["reason"]), ("lea", "director's note"))
        self.assertEqual(self.hero_x(), 5)

        address = f"/usd-assembly/{IN_SHOT}/choice?parent=010&line={BLOCKING}"
        self.assertEqual(self.client.delete(address).status_code, 200)
        self.assertEqual(self.states()[BLOCKING], ("v002", "current"))
        self.assertEqual(self.hero_x(), 7)

    def test_the_earlier_task_is_unused_until_somebody_chooses_it(self):
        self.publish_shot(moved(HERO, 9), "anim", "polish", "hero01")
        refresh_shot(self.project, *SHOT)
        self.assertEqual(self.states()[BLOCKING], (None, "unused"))
        self.choose(BLOCKING, "live")
        self.assertEqual((self.states()[BLOCKING], self.states()[POLISH]), (("v002", "current"), (None, "unused")))

    def test_a_choice_needs_a_reason_a_known_version_and_the_right(self):
        self.choose(BLOCKING, "v001", reason=" ", status=400)
        self.choose(BLOCKING, "v009", status=400)
        self.choose("anim/nothing/main", "v001", status=400)
        self.set_role(False)
        self.choose(BLOCKING, "v001", status=403)
        self.assertEqual(self.states()[BLOCKING], ("v002", "current"))

    def test_a_shot_that_was_never_assembled_says_it_then_is_assembled(self):
        file = self.project / "shots/010/0020/usd/shot_010_0020.usda"
        file.unlink()
        shot = self.shot()
        self.assertEqual((shot["files"], shot["waiting"][0]["code"]), ([], "notAssembled"))
        self.assertEqual({line["state"] for line in shot["lines"]}, {"missing"})
        self.assertEqual(self.client.post(f"/usd-assembly/{IN_SHOT}/assemble?parent=010").status_code, 200)
        self.assertTrue(file.is_file())

    def test_unknown_shot(self):
        self.read("demo/shot/0099?parent=010", status=404)
        self.read("demo/shot/0020", status=400)
        self.entities.get_entity.return_value = None
        self.read(f"{IN_SHOT}?parent=010", status=404)


if __name__ == "__main__":
    unittest.main()
