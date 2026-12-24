# Bricks milestone 1, step 6: GET /entities and /locations serve the injected providers.
#
# Data: the bricks_baseline temp project (asset char/utah with a geo .usda publish,
# 010 / 0010). One test swaps the provider through dependency_overrides, as the registry promises.

from __future__ import annotations

import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.bricks_baseline._fixture import PROJECT, BaselineProject


def _app() -> FastAPI:
    from routers import entities, locations

    app = FastAPI()
    app.include_router(entities.router, prefix="/entities")    # same prefixes as main.py
    app.include_router(locations.router, prefix="/locations")
    return app


class _Routes(unittest.TestCase):
    def setUp(self) -> None:
        self.env = BaselineProject(usd=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = _app()
        self.client = TestClient(self.app)

    def get(self, url: str, status: int = 200, **params):
        res = self.client.get(url, params=params)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()


class EntitiesRoutes(_Routes):
    def test_list_assets(self) -> None:
        body = self.get(f"/entities/{PROJECT}", kind="asset")
        self.assertEqual(body["kind"], "entity:asset")
        self.assertEqual([(e["ref"]["name"], e["type"]) for e in body["entities"]], [("utah", "type:char")])

    def test_list_all_and_by_parent(self) -> None:
        kinds = {e["ref"]["kind"] for e in self.get(f"/entities/{PROJECT}")["entities"]}
        self.assertEqual(kinds, {"entity:asset", "entity:sequence", "entity:shot"})
        shots = self.get(f"/entities/{PROJECT}", kind="shot", parent="010")["entities"]
        self.assertEqual([s["ref"]["name"] for s in shots], ["0010"])
        self.assertEqual(shots[0]["ref"]["parent"]["name"], "010")

    def test_get_entity(self) -> None:
        body = self.get(f"/entities/{PROJECT}/asset/utah")
        self.assertEqual(body["ref"], {"project": PROJECT, "kind": "entity:asset", "name": "utah",
                                       "parent": None})
        self.get(f"/entities/{PROJECT}/asset/nobody", status=404)

    def test_shot_needs_parent(self) -> None:
        self.get(f"/entities/{PROJECT}/shot/0010", status=400)
        self.assertEqual(self.get(f"/entities/{PROJECT}/shot/0010", parent="010")["ref"]["name"], "0010")

    def test_tasks(self) -> None:
        body = self.get(f"/entities/{PROJECT}/asset/utah/tasks")
        self.assertEqual([(t["name"], t["steps"]) for t in body["tasks"]],
                         [("model", ["step:geo"]), ("rig", ["step:rig"])])
        self.get(f"/entities/{PROJECT}/asset/nobody/tasks", status=404)

    def test_project_tasks(self) -> None:
        body = self.get(f"/entities/{PROJECT}/tasks", kind="asset")
        self.assertEqual(body["kind"], "entity:asset")
        self.assertEqual([(t["entity"]["name"], t["name"]) for t in body["tasks"]],
                         [("utah", "model"), ("utah", "rig")])
        self.assertEqual(self.get(f"/entities/{PROJECT}/tasks", assignee="nobody")["tasks"], [])
        self.get(f"/entities/{PROJECT}/tasks", status=400, kind="camera")
        self.get("/entities/NOPE/tasks", status=404)

    def test_persons(self) -> None:
        from utils import user_utils

        user_utils.create_user_dir("ALICE")
        user_utils.write_user_data("ALICE", {"first_name": "Alice", "last_name": "Doe"})
        body = self.get(f"/entities/{PROJECT}/persons")
        self.assertEqual(body["persons"], [{"key": "ALICE", "full_name": "Alice Doe",
                                            "display_name": "Alice Doe", "email": "",
                                            "departments": [], "id": "ALICE"}])
        self.get("/entities/NOPE/persons", status=404)
        # ?assignee= resolves through the persons: a full name finds the login's tasks.
        tasks = self.get(f"/entities/{PROJECT}/tasks", assignee="alice doe")
        self.assertEqual(tasks["person"], "ALICE")

    def test_bad_kind_and_unknown_project(self) -> None:
        self.get(f"/entities/{PROJECT}", status=400, kind="camera")
        self.get(f"/entities/{PROJECT}/camera/X", status=400)
        self.get("/entities/NOPE", status=404)

    def test_provider_is_injected(self) -> None:
        from flux_contracts import Entity, EntityRef, Project
        from providers import registry

        class _Fake:
            def list_projects(self):
                return [Project(PROJECT)]

            def list_entities(self, project, kind=None, parent=None):
                return [Entity(EntityRef(project, "entity:asset", "fake"))]

        self.app.dependency_overrides[registry.entities] = lambda: _Fake()
        names = [e["ref"]["name"] for e in self.get(f"/entities/{PROJECT}")["entities"]]
        self.assertEqual(names, ["fake"])


class LocationsRoutes(_Routes):
    def test_resolve_live(self) -> None:
        body = self.get(f"/locations/{PROJECT}/asset/utah", step="geo")
        self.assertIn("bricks_char_utah_geo_modeling_main_live.usda", body["path"])
        versions = self.get(f"/locations/{PROJECT}/asset/utah/versions", step="geo")["versions"]
        self.assertTrue(versions)
        self.assertEqual(body["version"], versions[-1])
        self.assertEqual(versions[0]["label"], "v001")

    def test_resolve_version(self) -> None:
        body = self.get(f"/locations/{PROJECT}/asset/utah", step="step:geo", version="v001")
        self.assertTrue(body["path"].replace("\\", "/").endswith(
            "/v001/bricks_char_utah_geo_modeling_main_v001.usda"), body["path"])
        self.assertEqual(body["version"], {"number": 1, "label": "v001"})

    def test_unpublished_and_errors(self) -> None:
        self.get(f"/locations/{PROJECT}/asset/utah", status=404, step="rig")
        self.get(f"/locations/{PROJECT}/asset/utah", status=404, step="geo", format="abc")
        self.get(f"/locations/{PROJECT}/asset/utah", status=404, step="geo", task="sculpt")
        self.get(f"/locations/{PROJECT}/asset/utah", step="geo", task="modeling", variant="main")
        self.get(f"/locations/{PROJECT}/asset/utah", status=400)
        self.get(f"/locations/{PROJECT}/asset/utah", status=400, step="geo", version="nope")
        self.get("/locations/NOPE/asset/utah", status=404, step="geo")
        self.assertEqual(self.get(f"/locations/{PROJECT}/asset/utah/versions", step="rig")["versions"], [])


if __name__ == "__main__":
    unittest.main()
