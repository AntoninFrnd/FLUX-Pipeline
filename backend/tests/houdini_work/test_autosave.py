# FLUX Work autosave (ADR 0090 point 6): rotating slots, the copy proposed at opening,
# recovery as the next version, the interval setting, the HTTP routes.

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from features.houdini_work import api as ws
from routers import houdini_work

ENV_MINUTES = "FLUX_HOUDINI_AUTOSAVE_MINUTES"


def _write(path: Path, body: bytes = b"hip", mtime: float | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class Interval(unittest.TestCase):
    def test_advanced_switch(self) -> None:
        from features.settings import api as settings_api

        self.assertIn("houdini_autosave_minutes", settings_api.SWITCHES)
        self.assertEqual(settings_api.check_value("houdini_autosave_minutes", 0), 0)
        self.assertEqual(settings_api.check_value("houdini_autosave_minutes", 15), 15)
        for bad in (-1, 121, 2.5, True, "5"):
            with self.assertRaises(ValueError):
                settings_api.check_value("houdini_autosave_minutes", bad)
        with mock.patch.dict(os.environ, {ENV_MINUTES: "7"}):
            self.assertEqual(settings_api.current_value("houdini_autosave_minutes"), 7)


class Routes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        self.project = tmp / "PROJ"
        self.project.mkdir()
        self.local = tmp / "local"
        app = FastAPI()
        app.include_router(houdini_work.router, prefix="/dcc/houdini/work")
        self.client = TestClient(app)
        patches = [
            mock.patch("core.paths.get_project_path", return_value=self.project),
            mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.local), ENV_MINUTES: "9"}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.ref = {"project": "PROJ", "seq": "seq010", "shot": "sh020", "task": "cfx"}
        self.folder = ws.work_dir(self.project, "seq010", "sh020", "cfx")

    def test_config(self) -> None:
        body = self.client.get("/dcc/houdini/work/autosave/config").json()
        self.assertEqual(body["minutes"], 9)
        self.assertTrue(body["dir"].replace("\\", "/").endswith("FLUX/houdini_autosave"))

    def test_slot_returns_local_path_and_rotates(self) -> None:
        names = []
        for i in range(4):
            res = self.client.post("/dcc/houdini/work/autosave/slot", json={**self.ref, "ext": ".hipnc"}).json()
            path = Path(res["path"])
            self.assertTrue(str(path).replace("\\", "/").startswith(str(self.local).replace("\\", "/")))
            self.assertNotIn(str(self.project).replace("\\", "/"), res["path"])
            _write(path, mtime=100.0 + i)
            names.append(path.name)
        self.assertEqual(names, ["a0.hipnc", "a1.hipnc", "a2.hipnc", "a0.hipnc"])

    def test_candidate_and_recover(self) -> None:
        r = ws.reserve_version(self.folder, author="a", ext=".hipnc", **self.ref)
        Path(r["hip"]).write_bytes(b"w1")
        ws.commit_version(self.folder, "w001")
        os.utime(r["hip"], (500.0, 500.0))
        url = "/dcc/houdini/work/autosave/candidate"
        self.assertIsNone(self.client.get(url, params=self.ref).json()["candidate"])
        slot = self.client.post("/dcc/houdini/work/autosave/slot", json={**self.ref, "ext": ".hipnc"}).json()
        _write(Path(slot["path"]), b"crash", mtime=900.0)
        cand = self.client.get(url, params=self.ref).json()["candidate"]
        self.assertEqual(cand["based_on"], "w001")
        res = self.client.post("/dcc/houdini/work/autosave/recover", json=self.ref).json()
        self.assertEqual(res["version"], "w002")
        self.assertEqual(Path(res["hip"]).read_bytes(), b"crash")
        again = self.client.post("/dcc/houdini/work/autosave/recover", json=self.ref)
        self.assertEqual(again.status_code, 409)


class HdaWiring(unittest.TestCase):
    def test_module_is_valid_python_and_wired(self) -> None:
        from dcc.houdini.hda.flux_work_hda import MODULE_FUNCTIONS

        compile(MODULE_FUNCTIONS, "<flux_work_module>", "exec")
        for token in ("autosave/config", "autosave/slot", "autosave/candidate", "autosave/recover",
                      "addEventLoopCallback", "setName", "_keep_dirty"):
            self.assertIn(token, MODULE_FUNCTIONS)


if __name__ == "__main__":
    unittest.main()
