"""/usd-render: what the Render page reads and changes at each level."""

from __future__ import annotations

import unittest
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from features.usd.reassembly import refresh_shot
from flux_usd import AOVS
from routers import usd_render

from tests.usd._shot_project import SHOT, ShotProjectTestCase, camera

IN_SHOT = {"sequence": SHOT[0], "shot": SHOT[1]}


class RenderRoutesTests(ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        self.rights = {"edit_entity", "project_settings"}
        for target, name, value in (
            (usd_render, "project_exists", lambda name: name == "demo"),
            (usd_render, "get_project_path", lambda _name: self.project),
            (usd_render.roles, "may_act", lambda _project: True),
            (usd_render.roles, "can", lambda _project, right: right in self.rights),
            (usd_render.config, "get_current_user", lambda: "lea"),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        app = FastAPI()
        app.include_router(usd_render.router, prefix="/usd-render")
        self.client = TestClient(app)
        self.publish_shot(camera(35), "layout", "camera")
        refresh_shot(self.project, *SHOT)

    def read(self, status=200, **level):
        response = self.client.get("/usd-render/demo", params=level)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def choose(self, key, value, status=200, **level):
        response = self.client.post("/usd-render/demo", params=level, json={"key": key, "value": value})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def test_each_level_says_what_it_changes(self):
        self.choose("samples", 64)
        shot = self.choose("aov/albedo", False, **IN_SHOT)
        self.assertEqual((shot["settings"]["samples"], shot["cameras"]), (64, ["/cameras/main"]))
        self.assertNotIn("albedo", shot["aovs"])
        self.assertEqual(shot["changes"]["project"]["samples"]["by"], "lea")
        self.assertEqual(list(shot["changes"]["shot"]), ["aov/albedo"])

        project = self.read()
        self.assertEqual((list(project["aovs"]), project["changes"]["shot"]), (list(AOVS), {}))

    def test_a_released_value_follows_the_level_above(self):
        self.choose("samples", 64)
        self.choose("samples", 8, sequence=SHOT[0])
        params = {"sequence": SHOT[0], "key": "samples"}
        response = self.client.delete("/usd-render/demo", params=params)
        self.assertEqual(response.json()["settings"]["samples"], 64)

    def test_what_is_refused(self):
        self.choose("samples", 0, status=400)
        self.choose("camera", "/cameras/gone", status=409, **IN_SHOT)
        self.read(status=404, sequence="999")
        self.rights.remove("project_settings")
        self.choose("samples", 4, status=403)
        self.choose("samples", 4, **IN_SHOT)


if __name__ == "__main__":
    unittest.main()
