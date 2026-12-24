"""$JOB = the project of the scene: when FLUX sets it, how a path is stored. Run on a stand-in for hou.

The same code was run in hython 22.0.474 without FLUX (2026-12-24).
"""

from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from dcc.houdini import autostart
from dcc.houdini.hda import (
    flux_exporter_hda,
    flux_importer_hda,
    flux_importer_lop_hda,
    flux_render_submit_hda,
    flux_shot_switch_hda,
    flux_unreal_live_hda,
    flux_work_hda,
)
from dcc.houdini.project_root import PROJECT_ROOT_CODE, WATCH_CODE


class _Hou(types.SimpleNamespace):
    """Variables of a Houdini session."""

    def __init__(self, **variables: str) -> None:
        super().__init__(variables=variables, hscript=lambda command: ("", ""))
        self.text = types.SimpleNamespace(expandString=self._expand)
        self.hipFileEventType = types.SimpleNamespace(AfterClear="clear", AfterLoad="load", BeforeSave="save")
        self.hipFile = _HipFile(self)

    def getenv(self, name: str) -> str | None:
        return self.variables.get(name)

    def putenv(self, name: str, value: str) -> None:
        self.variables[name] = value

    def _expand(self, text: str) -> str:
        for name, value in self.variables.items():
            text = text.replace(f"${name}", value)
        return text


class _HipFile:
    """The open scene. Events and names come in the order measured in hython 22.0.474."""

    def __init__(self, hou: _Hou) -> None:
        self.hou = hou
        self.callbacks: list = []
        self._open("untitled.hip", new=True)

    def path(self) -> str:
        return self._path

    def isNewFile(self) -> bool:
        return self._new

    def addEventCallback(self, callback) -> None:
        self.callbacks.append(callback)

    def new(self) -> None:
        self._open("untitled.hip", new=True)
        self._send("clear")

    def load(self, path: str, job: str) -> None:
        self._open(path, new=False)
        self._send("clear")
        self.hou.putenv("JOB", job)
        self._send("load")

    def save(self, path: str) -> None:
        self._open(path, new=False)
        self._send("save")

    def _open(self, path: str, *, new: bool) -> None:
        self._path, self._new = path, new

    def _send(self, event: str) -> None:
        for callback in self.callbacks:
            callback(event)


class ProjectRoot(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self._project("proj")
        self.file = f"{self.project}/assets/hero.usd"

    def _project(self, name: str) -> str:
        project = self.root / name
        (project / "_flux_setup").mkdir(parents=True)
        return project.as_posix()

    def _session(self, **variables: str) -> tuple[_Hou, dict]:
        hou = _Hou(**variables)
        self.enterContext(mock.patch.dict(sys.modules, {"hou": hou}))
        self.enterContext(mock.patch.dict(sys.__dict__))
        sys.__dict__.pop("_flux_job_watched", None)
        code: dict = {}
        exec(PROJECT_ROOT_CODE, code)
        return hou, code

    def test_the_default_of_houdini_is_replaced_by_the_project(self) -> None:
        for default in ("", os.getcwd(), os.path.expanduser("~")):
            with self.subTest(default):
                hou, code = self._session(JOB=default)
                self.assertEqual(code["flux_scene_path"](self.file), "$JOB/assets/hero.usd")
                self.assertEqual(hou.getenv("JOB"), self.project)

    def test_a_job_already_set_stays(self) -> None:
        chosen = self._project("other")
        hou, code = self._session(JOB=chosen)
        self.assertEqual(code["flux_scene_path"](self.file), self.file)
        self.assertEqual(hou.getenv("JOB"), chosen)

    def test_a_job_whose_folder_is_gone_is_replaced(self) -> None:
        hou, code = self._session(JOB=f"{self.root.as_posix()}/old_disk/proj")
        code["flux_set_job"](f"{self.project}/shots/w001.hip")
        self.assertEqual(hou.getenv("JOB"), self.project)

    def test_a_flux_path_of_the_project_becomes_a_job_path(self) -> None:
        _, code = self._session(FLUX=self.root.as_posix())
        self.assertEqual(code["flux_scene_path"]("$FLUX/proj/assets/hero.usd"), "$JOB/assets/hero.usd")

    def test_a_file_outside_a_project_keeps_its_path_and_sets_nothing(self) -> None:
        hou, code = self._session(FLUX=self.root.as_posix(), JOB=os.path.expanduser("~"))
        self.assertEqual(code["flux_scene_path"]("$FLUX/library/hero.usd"), "$FLUX/library/hero.usd")
        self.assertEqual(code["flux_scene_path"](os.path.expanduser("~/a.abc")), os.path.expanduser("~/a.abc").replace("\\", "/"))
        self.assertEqual(hou.getenv("JOB"), os.path.expanduser("~"))

    def test_a_folder_with_the_same_beginning_is_another_folder(self) -> None:
        _, code = self._session(JOB=self.project)
        neighbour = f"{self.project}_old/hero.usd"
        self.assertEqual(code["flux_scene_path"](neighbour), neighbour)

    def test_a_new_scene_takes_the_project_it_is_saved_in(self) -> None:
        second = self._project("second")
        hou, code = self._session(JOB=os.getcwd())
        exec(WATCH_CODE, code)
        hou.hipFile.save(f"{self.project}/shots/a.hip")
        self.assertEqual(hou.getenv("JOB"), self.project)
        hou.hipFile.new()
        hou.hipFile.save(f"{second}/shots/b.hip")
        self.assertEqual(hou.getenv("JOB"), second)
        self.assertEqual(code["flux_scene_path"](f"{second}/assets/hero.usd"), "$JOB/assets/hero.usd")

    def test_a_new_scene_filled_from_a_project_takes_it_without_the_autostart(self) -> None:
        second = self._project("second")
        hou, code = self._session(JOB=os.getcwd())
        code["flux_scene_path"](self.file)
        hou.hipFile.new()
        self.assertEqual(code["flux_scene_path"](f"{second}/assets/hero.usd"), "$JOB/assets/hero.usd")
        self.assertEqual(hou.getenv("JOB"), second)

    def test_a_loaded_scene_keeps_its_own_job(self) -> None:
        second = self._project("second")
        hou, code = self._session(JOB=os.getcwd())
        exec(WATCH_CODE, code)
        hou.hipFile.load(f"{second}/shots/b.hip", job=self.project)
        self.assertEqual(hou.getenv("JOB"), self.project)
        hou.hipFile.save(f"{second}/shots/b.hip")
        self.assertEqual(hou.getenv("JOB"), self.project)

    def test_a_session_is_watched_once(self) -> None:
        hou, code = self._session(JOB=os.getcwd())
        other_hda: dict = {}
        exec(PROJECT_ROOT_CODE, other_hda)
        for module in (code, other_hda, code):
            module["flux_set_job"](self.file)
        self.assertEqual(len(hou.hipFile.callbacks), 1)


class SelfContainedHdas(unittest.TestCase):
    def test_no_hda_fetches_its_code(self) -> None:
        builds = {
            "importer": flux_importer_hda._build_code("x.hda"),
            "importer_lop": flux_importer_lop_hda._build_code("x.hda"),
            "exporter": flux_exporter_hda._build_code("x.hda", "Sop"),
            "shot": flux_shot_switch_hda._build_code("x.hda"),
            "work": flux_work_hda._build_code("x.hda"),
            "render_submit": flux_render_submit_hda._build_code("x.hda"),
            "unreal_live": flux_unreal_live_hda._build_code("x.hda"),
        }
        for name, build in builds.items():
            with self.subTest(name):
                compile(build, name, "exec")
                self.assertNotIn("/module", build)
                self.assertIn("def on_loaded(node)", build)
                self.assertIn("def flux_scene_path(path)", build)


class InstalledScript(unittest.TestCase):
    def test_the_autostart_installs_it_and_the_uninstall_removes_it(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            prefs = Path(folder)
            autostart._deploy_scripts(prefs / "scripts")
            script = prefs / "scripts" / "flux_project_root.py"
            compile(script.read_text(encoding="utf-8"), script.name, "exec")
            autostart.purge_prefs_dir(prefs)
            self.assertFalse(script.exists())


if __name__ == "__main__":
    unittest.main()
