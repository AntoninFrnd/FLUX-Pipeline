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
from features.work import api as ws
from flux_work import SceneSetup, SceneState
from routers import work as work_router


def _hip(folder: Path, version: str, body: bytes = b"HouNC scene", ext: str = ".hipnc") -> Path:
    path = folder / f"{version}{ext}"
    path.write_bytes(body)
    return path


def _shot(seq: str, shot: str, task: str) -> ws.WorkRef:
    return ws.WorkRef(project="PROJ", task=task, seq=seq, shot=shot)


class WorkDir(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "PROJ"
        self.project.mkdir()

    def test_shot_work_lives_in_the_shot_work_folder(self) -> None:
        # ADR 0097 (2026-11-30): shots/[ep/]seq/shot/work/houdini/<step>.
        got = ws.work_dir(self.project, _shot("seq010", "sh020", "cfx"))
        self.assertEqual(got, self.project / "shots/seq010/sh020/work/houdini/cfx")
        self.assertEqual(ws.work_dir(self.project, _shot("seq010", "sh020", "light")),
                         self.project / "shots/seq010/sh020/work/houdini/light")

    def test_episode_is_in_the_path(self) -> None:
        from core.tokens_store import add_token

        add_token(self.project, "ep", "ep01")
        add_token(self.project, "seq", "seq010", "ep01")
        self.assertEqual(ws.work_dir(self.project, _shot("seq010", "sh020", "fx")),
                         self.project / "shots/ep01/seq010/sh020/work/houdini/fx")

    def test_sequence_task(self) -> None:
        self.assertEqual(ws.work_dir(self.project, _shot("seq010", "", "light")),
                         self.project / "shots/seq010/work/houdini/light")
        self.assertEqual(ws.work_dir(self.project, _shot("seq010", "", "render")),
                         self.project / "shots/seq010/work/houdini/render")

    def test_camel_case_step_is_kept(self) -> None:
        # D61: a camelCase step value is matched against tokens.json as is (no case folding).
        from core.tokens_store import add_token

        add_token(self.project, "step_shot", "groomSim")
        self.assertEqual(ws.work_dir(self.project, _shot("seq010", "sh020", "groomSim")),
                         self.project / "shots/seq010/sh020/work/houdini/groomSim")

    def test_an_asset_has_a_work_folder_per_software(self) -> None:
        rig = ws.WorkRef(project="PROJ", task="rig", software="maya", type="char", name="utah")
        self.assertEqual(ws.work_dir(self.project, rig), self.project / "assets/char/utah/work/maya/rig")

    def test_a_step_made_by_hand_is_accepted_a_reserved_one_is_not(self) -> None:
        self.assertEqual(ws.work_dir(self.project, _shot("seq010", "sh020", "fxFire")).name, "fxFire")
        for reserved in ("work", "live", "usd"):
            with self.assertRaises(ws.WorkError):
                ws.work_dir(self.project, _shot("seq010", "sh020", reserved))

    def test_unknown_task_and_bad_names_are_refused(self) -> None:
        with self.assertRaises(ws.WorkError):
            ws.work_dir(self.project, _shot("seq010", "sh020", "NOPE"))
        with self.assertRaises(ws.WorkError):
            ws.work_dir(self.project, _shot("../x", "sh020", "cfx"))


class DoorWiring(unittest.TestCase):
    def test_brick_work_folder_name_is_the_pipe_one(self) -> None:
        import flux_work
        from flux_naming.constants import WORK_DIR

        self.assertEqual(flux_work.WORK_DIR, WORK_DIR)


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
        app.include_router(work_router.router, prefix="/work")
        self.client = TestClient(app)
        self.ref = {"project": "PROJ", "seq": "seq010", "shot": "sh020", "task": "cfx"}

    def test_save_cycle_over_http(self) -> None:
        self.assertEqual(self.client.get("/work/tasks", params={"project": "PROJ"}).json()["tasks"],
                         ["cfx", "fx", "light", "render"])
        lock = self.client.post("/work/lock", json={**self.ref, "author": "adam", "host": "PC1"}).json()
        self.assertTrue(lock["ok"])
        res = self.client.post("/work/reserve",
                               json={**self.ref, "author": "adam", "host": "PC1", "category": "Sop",
                                     "license": "Commercial"}).json()
        self.assertEqual(res["version"], "w001")
        hip = Path(res["scene"])
        self.assertEqual((hip.parent, hip.name), (self.project / "shots/seq010/sh020/work/houdini/cfx", "w001.hip"))
        hip.write_bytes(b"scene")
        done = self.client.post("/work/commit", json={**self.ref, "version": "w001"})
        self.assertEqual(done.status_code, 200, done.text)
        st = self.client.get("/work/status",
                             params={**self.ref, "based_on": "w001", "author": "adam", "host": "PC1"}).json()
        self.assertEqual((st["latest"], st["diverged"], st["read_only"]), ("w001", False, False))
        manifest = json.loads((hip.parent / "w001.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["author"], manifest["category"], manifest["state"], manifest["project"]),
                         ("adam", "Sop", "ok", "PROJ"))
        work = self.client.get("/work/identify", params={"path": str(hip)}).json()["work"]
        self.assertEqual((work["task"], work["version"]), ("cfx", "w001"))
        self.assertIsNone(self.client.get("/work/identify",
                                          params={"path": str(self.project / "x.hip")}).json()["work"])

    def test_start_over_http(self) -> None:
        bundled = Path(self._tmp.name) / "bundled"
        bundled.mkdir()
        (bundled / "default_sop.hip").write_bytes(b"sop")
        with mock.patch.object(ws, "BUNDLED_TEMPLATES", bundled):
            got = self.client.post("/work/start", json={**self.ref, "host": "PC1"}).json()
            self.assertEqual(got["version"], "w000")
            self.assertTrue(got["scene"].endswith("/cfx/w000.hip"))
            nope = self.client.post("/work/start", json={**self.ref, "task": "light"})
            self.assertEqual(nope.status_code, 409)

    def test_a_look_test_starts_on_the_assembled_usd(self) -> None:
        hero = ws.WorkRef(project="PROJ", task="lookdev", type="char", name="hero")
        with self.assertRaisesRegex(ws.WorkError, "pas encore d'USD"):
            ws.scene_setup(self.project, hero)

        usd = self.project / "assets/char/hero/usd/asset_hero.usda"
        usd.parent.mkdir(parents=True)
        usd.write_text("#usda 1.0", encoding="utf-8")
        setup = ws.scene_setup(self.project, hero)
        self.assertEqual((setup.subject, setup.template), (usd.as_posix(), ""))

        own = self.project / "template/houdini_work/lookdev.hip"
        own.parent.mkdir(parents=True)
        own.write_bytes(b"mine")
        setup = ws.scene_setup(self.project, hero)
        self.assertEqual((setup.subject, setup.template), ("", own.as_posix()))

    def test_served_module_and_production_shots(self) -> None:
        code = self.client.get("/work/module").json()["code"]
        compile(code, "<flux_work module>", "exec")
        for name in ("def load(", "def save(", "def take_over(", "def bind(", "def on_created("):
            self.assertIn(name, code)
        # ADR 0090: one scene per work, native dirty flag, no cpio left.
        self.assertIn("hou.hipFile.hasUnsavedChanges()", code)
        self.assertIn('hou.hipFile.save(r["scene"])', code)
        for gone in ("cpio", "baseline_hash", "work_path", "WORK_"):
            self.assertNotIn(gone, code)
        from dcc.houdini.hda import flux_work_hda
        for category in ("Sop", "Lop"):
            build = flux_work_hda._build_code("x.hda", category)
            compile(build, "<flux_work build>", "exec")
            self.assertNotIn("work_path", build)
            self.assertIn('{ loaded_task != "" }', build)
        production = {"sequences": [{"id": "s1", "name": "seq010"}, {"id": "s2", "name": "seq020"}],
                      "shots": [{"seq_id": "s1", "name": "sh030"}, {"seq_id": "s1", "name": "sh010"},
                                {"seq_id": "zz", "name": "ORPHAN"}]}
        with mock.patch("features.production.api.load_production", return_value=production):
            got = self.client.get("/work/shots", params={"project": "PROJ"}).json()
        self.assertEqual(got["sequences"], [{"seq": "seq010", "shots": ["sh010", "sh030"]},
                                            {"seq": "seq020", "shots": []}])

    def test_tasks_by_network_and_templates(self) -> None:
        lop = self.client.get("/work/tasks", params={"project": "PROJ", "category": "Lop"}).json()
        self.assertEqual(lop["tasks"], ["light", "render"])
        sop = self.client.get("/work/tasks", params={"project": "PROJ", "category": "Sop"}).json()
        self.assertEqual(sop["tasks"], ["cfx", "fx"])
        # Shipped templates (work_template_build.py): one per network.
        for task, name in (("cfx", "default_sop.hip"), ("fx", "default_sop.hip"), ("light", "default_lop.hip"),
                           ("render", "default_lop.hip")):
            path, source = ws.template_hip(self.project, task)
            self.assertEqual((path.name, source), (name, "flux"))
        self.assertEqual(list(ws.BUNDLED_TEMPLATES.glob("*.cpio")), [])
        own = self.project / "template" / "houdini_work" / "CFX.hip"
        own.parent.mkdir(parents=True)
        own.write_bytes(b"x")
        cfx = self.client.get("/work/template", params={"project": "PROJ", "task": "cfx"}).json()
        self.assertEqual(cfx["source"], "project")

    def test_errors_are_http_errors(self) -> None:
        bad = self.client.post("/work/reserve", json={**self.ref, "task": "NOPE"})
        self.assertEqual(bad.status_code, 400)
        missing = self.client.post("/work/commit", json={**self.ref, "version": "w009"})
        self.assertEqual(missing.status_code, 409)

    def test_production_saves_and_lists_the_maya_and_houdini_scenes_of_an_asset(self) -> None:
        rig = {"project": "PROJ", "task": "rig", "type": "char", "name": "utah"}
        folder = self.project / "assets/char/utah/work"

        class Session:
            def __init__(self, port: int | None = None) -> None:
                self.ext = ".ma" if port else ".hip"

            def state(self) -> SceneState:
                return SceneState(path="", ext=self.ext)

            def save_as(self, path: str, ref: ws.WorkRef, version: str) -> None:
                Path(path).write_text("scene", encoding="utf-8")

        with (
            mock.patch.object(work_router, "MayaSession", Session),
            mock.patch.object(work_router, "HoudiniSession", Session),
            mock.patch.object(work_router, "maya_target", mock.AsyncMock(return_value=7001)),
        ):
            for software in ("maya", "houdini"):
                saved = self.client.post("/work/save", json={**rig, "software": software, "comment": "v"}).json()
                self.assertEqual((saved["saved"], saved["version"]), (True, "w001"))

        self.assertTrue((folder / "maya/rig/w001.ma").is_file())
        self.assertTrue((folder / "houdini/rig/w001.hip").is_file())
        listed = self.client.post("/work/versions", json=rig).json()["versions"]
        self.assertEqual({version["software"] for version in listed}, {"maya", "houdini"})

    def test_a_shot_scene_starts_ready_then_is_resumed_as_a_copy(self) -> None:
        shot = {"project": "PROJ", "task": "anim", "software": "maya", "seq": "010", "shot": "0020"}
        setups: list[SceneSetup] = []

        class Session:
            def __init__(self, port: int) -> None: ...

            def state(self) -> SceneState:
                return SceneState(path="", ext=".ma")

            def save_as(self, path: str, ref: ws.WorkRef, version: str) -> None:
                Path(path).write_text("scene", encoding="utf-8")

            def open(self, path: str) -> None: ...

            def new(self, setup: SceneSetup) -> None:
                setups.append(setup)

        planning = {
            "sequences": [{"id": "s1", "name": "010"}],
            "shots": [{"id": "p1", "seq_id": "s1", "name": "0020", "frame_start": 1001, "frame_end": 1050}],
        }
        with (
            mock.patch.object(work_router, "MayaSession", Session),
            mock.patch.object(work_router, "maya_target", mock.AsyncMock(return_value=7001)),
            mock.patch.object(ws.production, "load_production", return_value=planning),
        ):
            started = self.client.post("/work/start-scene", json=shot).json()
            resumed = self.client.post("/work/resume", json={**shot, "version": "w001"}).json()

        self.assertEqual((started["version"], resumed["version"], resumed["based_on"]), ("w001", "w002", "w001"))
        self.assertEqual(setups[0].frames, (1001, 1050))

    def test_a_file_of_any_software_is_added_to_a_task(self) -> None:
        asset = {"project": "PROJ", "task": "rig", "type": "char", "name": "utah"}
        source = self.project / "mine.spp"
        source.write_text("scene", encoding="utf-8")

        added = self.client.post("/work/add", json={**asset, "path": str(source), "comment": "v"}).json()
        refused = self.client.post("/work/add", json={**asset, "path": str(self.project / "mine.umap")})

        self.assertEqual((added["version"], added["comment"]), ("w001", "v"))
        self.assertTrue((self.project / "assets/char/utah/work/substance_painter/rig/w001.spp").is_file())
        self.assertEqual(refused.status_code, 400)

    def test_resuming_starts_a_software_that_is_not_running(self) -> None:
        folder = ws.work_dir(self.project, _shot("010", "0020", "fx"))
        saved = ws.reserve_version(folder, _shot("010", "0020", "fx"), author="a", host="h")
        Path(saved["scene"]).write_text("scene", encoding="utf-8")
        ws.commit_version(folder, saved["version"])
        request = {"project": "PROJ", "task": "fx", "seq": "010", "shot": "0020", "version": "w001", "launch": True}

        with mock.patch("features.work.launch_session.launcher.launch_dcc", return_value=True) as launch:
            resumed = self.client.post("/work/resume", json=request).json()

        self.assertEqual(resumed["version"], "w002")
        launch.assert_called_once_with("houdini", resumed["scene"])

    def test_two_saves_in_the_same_second_stay_newest_first(self) -> None:
        saved = {"state": "ok", "scene": "x.hip", "date": "2026-01-01T10:00:00+00:00"}
        stored = [{**saved, "version": "w001"}, {**saved, "version": "w002"}]
        ref = _shot("010", "0020", "fx")

        nothing_elsewhere = [[] for _ in range(len(ws.SOFTWARE_EXTS) - 1)]
        with mock.patch.object(ws, "list_versions", side_effect=[*nothing_elsewhere, stored]):
            listed = ws.work_versions(self.project, ref)

        self.assertEqual([version["version"] for version in listed], ["w002", "w001"])


if __name__ == "__main__":
    unittest.main()
