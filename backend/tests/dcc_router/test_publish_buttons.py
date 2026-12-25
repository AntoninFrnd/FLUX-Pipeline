"""What the publish buttons of Maya and Houdini say and hear, against the real routes on a free port."""

from __future__ import annotations

import os
import socket
import threading
import time
import unittest
from unittest import mock

import uvicorn
from dcc import flux_client

from tests.dcc_router import test_usd_publish_routes as routes
from tests.usd._project import model

ENTITY = {"project": "demo", "type": "char", "name": "hero", "step": "geo", "task": "modeling", "variant": "main"}
BODY = {**routes.MODEL, "nodes": ["|hero"]}


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class PublishButtonTests(routes.UsdPublishRouteCase):
    def setUp(self):
        super().setUp()
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(self.client.app, host="127.0.0.1", port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(setattr, server, "should_exit", True)
        while not server.started:
            time.sleep(0.01)
        environment = mock.patch.dict(os.environ, {"FLUX_PORT": str(port)})
        environment.start()
        self.addCleanup(environment.stop)

    def test_the_scene_name_fills_the_entity(self):
        self.patch("core.config.get_last_project", return_value="last")
        scene = flux_client.guess_scene(str(self.root / "demo" / "work" / f"{routes.NAME}_v003.ma"))
        self.assertEqual({key: scene[key] for key in ENTITY}, ENTITY)
        self.assertEqual(scene["steps"], {"model": "geo", "look": "shading", "rig": "rig", "groom": "groom"})

        for unknown in ("", str(self.root.parent / "untitled.hip")):
            with self.subTest(unknown):
                scene = flux_client.guess_scene(unknown)
                self.assertEqual((scene["project"], scene["name"], scene["step"]), ("last", "", ""))

    def test_a_shot_scene_fills_the_shot(self):
        scene = flux_client.guess_scene("demo_sq010_sh0020_anim_blocking_main.ma")
        self.assertEqual((scene["name"], scene["seq"], scene["shot"], scene["step"]), ("", "010", "0020", "anim"))

    def test_the_publish_name_comes_from_flux(self):
        self.assertEqual(flux_client.publish_name(ENTITY), routes.NAME)
        with self.assertRaisesRegex(flux_client.FluxError, "task"):
            flux_client.publish_name({**ENTITY, "task": ""})

    def test_published_with_every_warning(self):
        answer = flux_client.publish_usd("maya", BODY)
        self.assertEqual((answer.published, answer.needs_reason), (True, False))
        self.assertEqual(answer.lines, ["v001 : Publish réussi", "one sentence"])

    def test_refused_then_accepted_with_a_reason(self):
        self.exported = model(unit=0.01)
        refused = flux_client.publish_usd("houdini", BODY)
        self.assertEqual((refused.published, refused.needs_reason, len(refused.lines)), (False, True, 1))
        accepted = flux_client.publish_usd("houdini", {**BODY, "override_reason": "old scene"})
        self.assertTrue(accepted.published)
        self.assertIn(f"Accepté : {refused.lines[0]}", accepted.lines)

    def test_export_refusal_is_one_sentence(self):
        self.refusal = "nothing to export"
        self.assertEqual(flux_client.publish_usd("maya", BODY), flux_client.Answer(False, ["nothing to export"]))

    def test_flux_not_running(self):
        with mock.patch.dict(os.environ, {"FLUX_PORT": str(free_port())}):
            self.assertEqual(flux_client.publish_usd("maya", BODY).lines, [flux_client.NOT_RUNNING])
            with self.assertRaisesRegex(flux_client.FluxError, "n'est pas ouvert"):
                flux_client.guess_scene("")


if __name__ == "__main__":
    unittest.main()
