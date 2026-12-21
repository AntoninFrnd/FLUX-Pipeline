# FLUX Work (ADR 0051, ADR 0090): work folders per department, wNNN scenes taken by an
# atomic create (never reused, never overwritten), extension from the license, commit once
# the scene is on disk, template copied into w000, a scene identified by its manifest,
# indicative lock with takeover, divergence when the newest version is not the loaded one.

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from features.houdini_work import api as ws
from routers import houdini_work


def _hip(folder: Path, version: str, body: bytes = b"HouNC scene", ext: str = ".hipnc") -> Path:
    path = folder / f"{version}{ext}"
    path.write_bytes(body)
    return path


class WorkDir(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "PROJ"
        self.project.mkdir()

    def test_shot_work_lives_in_the_shot_work_folder(self) -> None:
        # ADR 0097 (2026-11-30): shots/[ep/]seq/shot/work/houdini/<step>.
        got = ws.work_dir(self.project, "seq010", "sh020", "cfx")
        self.assertEqual(got, self.project / "shots/seq010/sh020/work/houdini/cfx")
        self.assertEqual(ws.work_dir(self.project, "seq010", "sh020", "light"),
                         self.project / "shots/seq010/sh020/work/houdini/light")

    def test_episode_is_in_the_path(self) -> None:
        from core.tokens_store import add_token

        add_token(self.project, "ep", "ep01")
        add_token(self.project, "seq", "seq010", "ep01")
        self.assertEqual(ws.work_dir(self.project, "seq010", "sh020", "fx"),
                         self.project / "shots/ep01/seq010/sh020/work/houdini/fx")

    def test_sequence_task(self) -> None:
        self.assertEqual(ws.work_dir(self.project, "seq010", "", "light"),
                         self.project / "shots/seq010/work/houdini/light")
        self.assertEqual(ws.work_dir(self.project, "seq010", "", "render"),
                         self.project / "shots/seq010/work/houdini/render")

    def test_camel_case_step_is_kept(self) -> None:
        # D61: a camelCase step value is matched against tokens.json as is (no case folding).
        from core.tokens_store import add_token

        add_token(self.project, "step_shot", "groomSim")
        self.assertEqual(ws.work_dir(self.project, "seq010", "sh020", "groomSim"),
                         self.project / "shots/seq010/sh020/work/houdini/groomSim")

    def test_unknown_task_and_bad_names_are_refused(self) -> None:
        with self.assertRaises(ws.WorkError):
            ws.work_dir(self.project, "seq010", "sh020", "NOPE")
        with self.assertRaises(ws.WorkError):
            ws.work_dir(self.project, "../x", "sh020", "cfx")


class DoorWiring(unittest.TestCase):
    def test_brick_work_folder_name_is_the_pipe_one(self) -> None:
        from flux_houdini_work import WORK_SUBDIR
        from flux_naming.constants import WORK_DIR

        self.assertEqual(WORK_SUBDIR[0], WORK_DIR)


class Routes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "PROJ"
        self.project.mkdir()
        patcher = mock.patch("core.paths.get_project_path", return_value=self.project)
        patcher.start()
        self.addCleanup(patcher.stop)
        app = FastAPI()
        app.include_router(houdini_work.router, prefix="/dcc/houdini/work")
        self.client = TestClient(app)
        self.ref = {"project": "PROJ", "seq": "seq010", "shot": "sh020", "task": "cfx"}

    def test_save_cycle_over_http(self) -> None:
        self.assertEqual(self.client.get("/dcc/houdini/work/tasks", params={"project": "PROJ"}).json()["tasks"],
                         ["cfx", "fx", "light", "render"])
        lock = self.client.post("/dcc/houdini/work/lock", json={**self.ref, "author": "adam", "host": "PC1"}).json()
        self.assertTrue(lock["ok"])
        res = self.client.post("/dcc/houdini/work/reserve",
                               json={**self.ref, "author": "adam", "host": "PC1", "category": "Sop",
                                     "license": "Commercial"}).json()
        self.assertEqual(res["version"], "w001")
        hip = Path(res["hip"])
        self.assertEqual((hip.parent, hip.name), (self.project / "shots/seq010/sh020/work/houdini/cfx", "w001.hip"))
        hip.write_bytes(b"scene")
        done = self.client.post("/dcc/houdini/work/commit", json={**self.ref, "version": "w001"})
        self.assertEqual(done.status_code, 200, done.text)
        st = self.client.get("/dcc/houdini/work/status",
                             params={**self.ref, "based_on": "w001", "author": "adam", "host": "PC1"}).json()
        self.assertEqual((st["latest"], st["diverged"], st["read_only"]), ("w001", False, False))
        manifest = json.loads((hip.parent / "w001.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["author"], manifest["category"], manifest["state"], manifest["project"]),
                         ("adam", "Sop", "ok", "PROJ"))
        work = self.client.get("/dcc/houdini/work/identify", params={"path": str(hip)}).json()["work"]
        self.assertEqual((work["task"], work["version"]), ("cfx", "w001"))
        self.assertIsNone(self.client.get("/dcc/houdini/work/identify",
                                          params={"path": str(self.project / "x.hip")}).json()["work"])

    def test_start_over_http(self) -> None:
        bundled = Path(self._tmp.name) / "bundled"
        bundled.mkdir()
        (bundled / "default_sop.hip").write_bytes(b"sop")
        with mock.patch.object(ws, "BUNDLED_TEMPLATES", bundled):
            got = self.client.post("/dcc/houdini/work/start", json={**self.ref, "host": "PC1"}).json()
            self.assertEqual(got["version"], "w000")
            self.assertTrue(got["hip"].endswith("/cfx/w000.hip"))
            nope = self.client.post("/dcc/houdini/work/start", json={**self.ref, "task": "light"})
            self.assertEqual(nope.status_code, 409)

    def test_served_module_and_production_shots(self) -> None:
        code = self.client.get("/dcc/houdini/work/module").json()["code"]
        compile(code, "<flux_work module>", "exec")
        for name in ("def load(", "def save(", "def take_over(", "def bind(", "def on_created("):
            self.assertIn(name, code)
        # ADR 0090: one scene per work, native dirty flag, no cpio left.
        self.assertIn("hou.hipFile.hasUnsavedChanges()", code)
        self.assertIn('hou.hipFile.save(r["hip"])', code)
        for gone in ("cpio", "baseline_hash", "work_path", "WORK_"):
            self.assertNotIn(gone, code)
        from dcc.houdini.hda import flux_work_hda
        compile(flux_work_hda.BOOTSTRAP, "<flux_work bootstrap>", "exec")
        for category in ("Sop", "Lop"):
            build = flux_work_hda._build_code("x.hda", category)
            compile(build, "<flux_work build>", "exec")
            self.assertNotIn("work_path", build)
            self.assertIn('{ loaded_task != "" }', build)
        production = {"sequences": [{"id": "s1", "name": "seq010"}, {"id": "s2", "name": "seq020"}],
                      "shots": [{"seq_id": "s1", "name": "sh030"}, {"seq_id": "s1", "name": "sh010"},
                                {"seq_id": "zz", "name": "ORPHAN"}]}
        with mock.patch("features.production.api.load_production", return_value=production):
            got = self.client.get("/dcc/houdini/work/shots", params={"project": "PROJ"}).json()
        self.assertEqual(got["sequences"], [{"seq": "seq010", "shots": ["sh010", "sh030"]},
                                            {"seq": "seq020", "shots": []}])

    def test_tasks_by_network_and_templates(self) -> None:
        lop = self.client.get("/dcc/houdini/work/tasks", params={"project": "PROJ", "category": "Lop"}).json()
        self.assertEqual(lop["tasks"], ["light", "render"])
        sop = self.client.get("/dcc/houdini/work/tasks", params={"project": "PROJ", "category": "Sop"}).json()
        self.assertEqual(sop["tasks"], ["cfx", "fx"])
        with mock.patch("features.folder_manager.api.sequence_shots",
                        return_value=[{"shot": "sh010"}, {"shot": "sh020"}, {"shot": "sh030"}, {"shot": "sh040"}]):
            tpl = self.client.get("/dcc/houdini/work/template",
                                  params={"project": "PROJ", "task": "render", "seq": "seq010"}).json()
        # Shipped templates (work_template_build.py): RENDER, then one per network.
        self.assertEqual(tpl["source"], "flux")
        self.assertTrue(tpl["hip"].endswith("resources/scenes/houdini/work/render.hip"))
        for task, name in (("cfx", "default_sop.hip"), ("fx", "default_sop.hip"), ("light", "default_lop.hip")):
            path, source = ws.template_hip(self.project, task)
            self.assertEqual((path.name, source), (name, "flux"))
        self.assertEqual(list(ws.BUNDLED_TEMPLATES.glob("*.cpio")), [])
        self.assertEqual((tpl["setup"]["seq"], tpl["setup"]["blocks"]), ("seq010", 4))
        self.assertIn("def grow_to", tpl["setup"]["sequence_module"])
        cfx = self.client.get("/dcc/houdini/work/template", params={"project": "PROJ", "task": "cfx"}).json()
        self.assertIsNone(cfx["setup"])
        own = self.project / "template" / "houdini_work" / "CFX.hip"
        own.parent.mkdir(parents=True)
        own.write_bytes(b"x")
        cfx = self.client.get("/dcc/houdini/work/template", params={"project": "PROJ", "task": "cfx"}).json()
        self.assertEqual(cfx["source"], "project")

    def test_errors_are_http_errors(self) -> None:
        bad = self.client.post("/dcc/houdini/work/reserve", json={**self.ref, "task": "NOPE"})
        self.assertEqual(bad.status_code, 400)
        missing = self.client.post("/dcc/houdini/work/commit", json={**self.ref, "version": "w009"})
        self.assertEqual(missing.status_code, 409)


if __name__ == "__main__":
    unittest.main()
