"""The two USD publish routes: what they ask Maya and Houdini, and what they answer. The softwares are faked."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from routers import dcc as dcc_router

from tests.usd._project import UsdProjectTestCase, model

NAME = "demo_char_hero_geo_modeling_main"
MODEL = {"project_name": "demo", "filename": NAME, "department": "model", "user": "tester"}


class UsdPublishRouteCase(UsdProjectTestCase):
    """The publish routes on a temporary project, the softwares faked."""

    def setUp(self):
        super().setUp()
        self.patch("core.paths.get_projects_dir", return_value=self.root)
        self.patch("features.publisher.api.log_publish")
        self.patch("routers.dcc.maya_target", new=mock.AsyncMock(return_value=7999))
        maya = self.patch("dcc.usd_publish.maya_connection.send_command_direct")
        maya.side_effect = lambda code, **_: self.run_code(code)
        houdini = self.patch("dcc.usd_publish.HoudiniClient").return_value
        houdini.is_connected.return_value = True
        houdini.run.side_effect = lambda code, **_: {"error": self.run_code(code)}

        # What the software exports, or the sentence it refuses with.
        self.exported = model()
        self.refusal = ""
        self.asked = {}

        app = FastAPI()
        app.include_router(dcc_router.router, prefix="/dcc")
        self.client = TestClient(app)

    def patch(self, target, **options):
        patcher = mock.patch(target, **options)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def run_code(self, code):
        """Stand in for the software: read the request named by the code, write the USD and the answer."""
        request, answer = re.search(r"answer_export\('(.+)', '(.+)'\)", code).groups()
        self.asked = json.loads(Path(request).read_text(encoding="utf-8"))
        reply = {"error": self.refusal} if self.refusal else {"warnings": ["one sentence"], "loaded": []}
        Path(self.asked["file"]).write_text(self.exported, encoding="utf-8")
        Path(answer).write_text(json.dumps(reply), encoding="utf-8")
        return ""

    def publish(self, software, status, **fields):
        answer = self.client.post(f"/dcc/{software}/publish-usd", json={**MODEL, **fields})
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()


class UsdPublishRouteTests(UsdPublishRouteCase):
    def test_both_softwares_publish_the_same_way(self):
        for software, version in (("maya", "v001"), ("houdini", "v002")):
            with self.subTest(software):
                reply = self.publish(software, 200, nodes=["|hero"])
                self.assertEqual((self.asked["department"], self.asked["nodes"]), ("model", ["|hero"]))
                self.assertEqual((reply["success"], reply["version"], reply["live_lock"]), (True, version, None))
                self.assertEqual((reply["message"], reply["warnings"]), ("Publish réussi", ["one sentence"]))
                self.assertTrue(Path(reply["dest_path"]).is_file())
                self.assertEqual(len(reply["component"]["files"]), 3)
                self.assertEqual(reply["component"]["waiting"], [])

    def test_warning_needs_a_reason(self):
        self.exported = model(unit=0.01)
        detail = self.publish("maya", 409)["detail"]
        self.assertTrue(detail["needs_reason"])
        self.assertEqual((detail["findings"][0]["level"], detail["findings"][0]["code"]), ("warning", "metersPerUnit"))
        self.assertEqual(detail["findings"][0]["where"], NAME)
        reply = self.publish("maya", 200, override_reason="old scene")
        self.assertEqual(reply["findings"], detail["findings"])

    def test_refusals(self):
        self.publish("maya", 400, project_name="nowhere")
        self.publish("maya", 400, department="rig")
        self.refusal = "nothing to export: select what to publish"
        for software in ("maya", "houdini"):
            self.assertEqual(self.publish(software, 422)["detail"], self.refusal)

    def test_software_that_does_not_answer(self):
        with mock.patch("dcc.usd_publish.maya_connection.send_command_direct", return_value=None):
            self.publish("maya", 503)
        with mock.patch("dcc.usd_publish.HoudiniClient") as client:
            client.return_value.is_connected.return_value = False
            self.publish("houdini", 503)

    def test_software_that_fails_without_an_answer(self):
        with mock.patch("dcc.usd_publish.maya_connection.send_command_direct", return_value="NameError: x"):
            self.assertIn("NameError: x", self.publish("maya", 422)["detail"])


if __name__ == "__main__":
    unittest.main()
