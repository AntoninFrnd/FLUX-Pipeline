# test_live_routes.py - show, lock and unlock the live version by route and by `flux live`, and who may.
#
# Data: the bricks_baseline temp project (asset char/utah, geo modeling, v001 in .usda).

from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

from core.publish_store.publish_layout import publish_into_layout
from fastapi import FastAPI
from fastapi.testclient import TestClient
from flux_naming import layout
from flux_naming.naming import build_filename, get_base_name

from tests.bricks_baseline._fixture import PROJECT, PUBLISHED, BaselineProject

URL = f"/locations/{PROJECT}/asset/utah/live"
LOCK = {"version": "v001", "reason": "v002 is broken"}
USDA = '#usda 1.0\n(\n    defaultPrim = "utah"\n)\ndef Xform "utah"\n{\n}\n'


class _Live(unittest.TestCase):
    def setUp(self) -> None:
        from features.roles import api as roles
        from routers import dcc, locations, publish

        self.env = BaselineProject(usd=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        patch = mock.patch("core.config.get_current_user", return_value="EVE")
        self.user = patch.start()
        self.addCleanup(patch.stop)
        roles.init_project_roles(PROJECT, "EVE")
        self.dest = layout.variant_dir(self.env.project, PUBLISHED)
        self.base = get_base_name(build_filename(PUBLISHED))

        app = FastAPI()
        app.include_router(locations.router, prefix="/locations")
        app.include_router(publish.router, prefix="/publish")
        app.include_router(dcc.router, prefix="/dcc")
        self.client = TestClient(app)

    def publish(self, ext: str = ".usda") -> None:
        source = self.env.root / f"source{ext}"
        source.write_text(USDA, encoding="utf-8")
        publish_into_layout(source, self.dest, self.base)

    def call(self, method: str, status: int = 200, body: dict | None = None, **params):
        answer = self.client.request(method, URL, json=body, params={"step": "geo", **params})
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()


class LiveRoutes(_Live):
    def test_show_lock_unlock(self) -> None:
        self.publish()
        self.assertEqual(
            self.call("GET"),
            {
                "version": "v002",
                "newest": "v002",
                "lock": None,
                "can_lock": True,
                "formats": ["usda"],
                "warnings": [],
            },
        )
        locked = self.call("PUT", body=LOCK)
        self.assertEqual((locked["version"], locked["newest"]), ("v001", "v002"))
        self.assertEqual(set(locked["lock"]), {"by", "at", "reason"})
        self.assertEqual((locked["lock"]["by"], locked["lock"]["reason"]), ("EVE", "v002 is broken"))
        self.assertEqual(self.call("GET"), locked)

        followed = self.call("DELETE")
        self.assertEqual((followed["version"], followed["lock"]), ("v002", None))

    def test_refusals(self) -> None:
        self.call("GET", status=404, step="rig")
        self.call("PUT", status=404, body=LOCK, step="rig")
        self.call("PUT", status=400, body={**LOCK, "reason": " "})
        self.call("PUT", status=400, body={**LOCK, "version": "v009"})

    def test_missing_format_asks_first(self) -> None:
        self.publish()
        self.publish(".abc")
        answer = self.call("PUT", status=409, body={**LOCK, "version": "v002"})
        self.assertEqual(answer["detail"], {"missing_formats": ["abc"]})
        self.call("PUT", body={**LOCK, "version": "v002", "accept_missing": True})

    def test_a_held_file_is_a_503(self) -> None:
        with mock.patch("core.publish_store.live_pointer._install", side_effect=PermissionError("held")):
            self.call("PUT", status=503, body=LOCK)
        self.assertIsNone(self.call("GET")["lock"])

    def test_publish_on_a_locked_task_says_so(self) -> None:
        self.call("PUT", body=LOCK)
        source = self.env.root / f"{self.base}.usda"
        source.write_text(USDA, encoding="utf-8")
        body = {"source_path": str(source), "project_name": PROJECT, "user": "EVE"}
        nothing_reads_it = {"issues": [], "proxy": None, "proxy_problem": "", "asset": None, "asset_problem": ""}
        with mock.patch("features.usd.api.after_usd_publish", create=True, return_value=nothing_reads_it):
            answer = self.client.post("/publish", json=body).json()
        self.assertTrue(answer["success"], answer)
        self.assertEqual(answer["live_lock"], {"version": "v001", "by": "EVE", "reason": "v002 is broken"})
        self.assertEqual(answer["message"], "v002 est publiée, live reste sur v001, bloquée par EVE")
        self.assertEqual(self.call("GET")["version"], "v001")


    def test_publish_from_a_software_says_so(self) -> None:
        source = self.env.root / "export.abc"
        source.write_text("abc", encoding="utf-8")
        body = {"project_name": PROJECT, "source_path": str(source), "target_name": self.base, "user": "EVE"}
        self.assertIsNone(self.client.post("/dcc/marvelous/publish", json=body).json()["live_lock"])
        self.call("PUT", body=LOCK)
        answer = self.client.post("/dcc/marvelous/publish", json=body).json()
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(answer["live_lock"], {"version": "v001", "by": "EVE", "reason": "v002 is broken"})


class WhoMayLock(_Live):
    def _as(self, name: str, role: str) -> None:
        from features.roles import api as roles

        with mock.patch("features.roles.api._give_free_space"):
            roles.set_role(PROJECT, name, role, actor="EVE")
        self.user.return_value = name

    def _assign(self, artist: str) -> None:
        from features.production import api as production

        document = production.load_production(PROJECT)
        document["assets"][0]["step_details"] = {"model": {"assignee": artist}}
        self.assertTrue(production.save_production(PROJECT, document))

    def test_lead(self) -> None:
        self._as("LEO", "lead")
        self.call("PUT", body=LOCK)

    def test_artist_of_another_task(self) -> None:
        self._as("ADAM", "artist")
        self._assign("BOB")
        self.assertFalse(self.call("GET")["can_lock"])
        self.call("PUT", status=403, body=LOCK)
        self.call("DELETE", status=403)

    def test_artist_of_the_task(self) -> None:
        self._as("ADAM", "artist")
        self._assign("BOB, Adam")
        self.assertTrue(self.call("GET")["can_lock"])
        self.assertEqual(self.call("PUT", body=LOCK)["lock"]["by"], "ADAM")

    def test_nobody_connected(self) -> None:
        self.user.return_value = None
        self.assertFalse(self.call("GET")["can_lock"])
        self.call("PUT", status=403, body=LOCK)


class CommandLine(_Live):
    def _flux(self, *args: str) -> tuple[int, str, str]:
        import flux_cli

        out, err = io.StringIO(), io.StringIO()
        address = [PROJECT, "asset", "utah", "--step", "geo"]
        with (
            mock.patch("flux_cli.use_saved_artist"),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = flux_cli.main(["live", args[0], *address, *args[1:]])
        return code, out.getvalue(), err.getvalue()

    def test_lock_show_unlock(self) -> None:
        self.publish()
        code, out, _err = self._flux("lock", "--version", "v001", "--reason", "broken")
        self.assertEqual((code, json.loads(out)["version"]), (0, "v001"))
        self.assertEqual(json.loads(self._flux("show")[1]), self.call("GET"))
        self.assertEqual(json.loads(self._flux("unlock")[1])["version"], "v002")

    def test_refusal(self) -> None:
        code, out, err = self._flux("lock", "--version", "v009", "--reason", "broken")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("v009", err)


if __name__ == "__main__":
    unittest.main()
