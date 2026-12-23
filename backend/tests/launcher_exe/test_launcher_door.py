"""The launcher door: exe chosen in the FLUX settings, FLUX startup scripts and frame range, nothing started.

The engine rules (detection, quoting, clean environment) are tested in bricks/flux_launcher.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import main
from fastapi.testclient import TestClient
from features.folder_manager import api as folders_door
from features.launcher import api


class LauncherDoor(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.exe = os.path.join(self._tmp.name, "app.exe")
        Path(self.exe).write_bytes(b"")
        no_project = mock.patch.object(api.project_utils, "get_current_project", return_value=None)
        no_project.start()
        self.addCleanup(no_project.stop)

    def launch(self, dcc, scene=None):
        """Launch *dcc* through the door with the settings choosing self.exe; returns (arguments, env)."""
        with mock.patch("core.config.get_dcc_exe", return_value=self.exe), \
                mock.patch.object(api, "start_detached") as start:
            self.assertTrue(api.launch_dcc(dcc, scene))
        return start.call_args.args

    def test_startup_scripts_are_shipped(self):
        for arguments in api.startup_scripts(api.STARTUP_DIR).values():
            self.assertTrue(Path(arguments[-1]).is_file(), arguments[-1])

    def test_empty_maya_starts_on_the_flux_frame_range(self):
        arguments, environment = self.launch("maya")
        self.assertEqual(arguments[:2], [self.exe, "-script"])
        self.assertTrue(arguments[2].endswith("flux_frame_range.mel"))
        self.assertEqual((environment["FLUX_FRAME_START"], environment["FLUX_FRAME_END"]), ("1001", "1050"))

    def test_empty_houdini_runs_the_cmd_script(self):
        arguments, environment = self.launch("houdini")
        self.assertTrue(arguments[1].endswith("flux_frame_range.cmd"))
        self.assertEqual(environment["FLUX_FRAME_START"], "1001")

    def test_scene_keeps_its_own_range(self):
        arguments, environment = self.launch("maya", r"D:\prod\render.ma")
        self.assertEqual(arguments, [self.exe, r"D:\prod\render.ma"])
        self.assertNotIn("FLUX_FRAME_START", environment)

    def test_other_dcc_is_untouched(self):
        arguments, environment = self.launch("nuke")
        self.assertEqual(arguments, [self.exe])
        self.assertNotIn("FLUX_FRAME_START", environment)

    def test_chosen_exe_is_saved_in_the_settings(self):
        with mock.patch("core.config.set_dcc_exe") as save:
            api.set_custom_exe_path("maya", self.exe)
        save.assert_called_once_with("maya", self.exe)

    def test_launch_exe_cleans_the_environment(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": "/leak"}), mock.patch.object(api, "start_detached") as start:
            self.assertTrue(api.launch_exe(self.exe, label="3ds Max"))
        arguments, environment = start.call_args.args
        self.assertEqual(arguments, [self.exe])
        self.assertNotIn("PYTHONPATH", environment)

    def test_start_failure_is_false(self):
        with mock.patch.object(api, "start_detached", side_effect=OSError("no")):
            self.assertFalse(api.launch_exe(self.exe))


class ProjectVersion(unittest.TestCase):
    """The version chosen in the project settings, through POST /dcc/launch. No software is started."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.maya_2025 = self.install("Maya2025")
        self.maya_2026 = self.install("Maya2026")
        self.settings: dict[str, object] = {}
        environ = mock.patch.dict(
            os.environ, {"PROGRAMW6432": str(self.root), "PROGRAMFILES": str(self.root), "FLUX_MAYA_EXE": ""}
        )
        environ.start()
        self.addCleanup(environ.stop)

        # The registry of this PC would add its real installs.
        detector = api.Detector
        self.patch("features.launcher.api.Detector", lambda chosen, env: detector(chosen, env, lambda key: []))
        self.patch("features.launcher.api.project_utils.get_current_project", return_value="PROJ")
        self.patch("features.launcher.api.paths.get_project_path", return_value=self.root)
        self.patch("features.folder_manager.api.read_project_config", side_effect=lambda path: self.settings)
        self.config_exe = self.patch("core.config.get_dcc_exe", return_value=None)
        self.start = self.patch("features.launcher.api.start_detached")

    def patch(self, target, *args, **kwargs):
        patcher = mock.patch(target, *args, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def install(self, folder):
        exe = self.root / "Autodesk" / folder / "bin" / "maya.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        return os.path.normpath(exe)

    def launch(self, **body):
        """POST /dcc/launch for Maya; returns (answer, exe started or None)."""
        answer = self.client.post("/dcc/launch", json={"dcc": "maya", **body}).json()
        started = self.start.call_args.args[0][0] if self.start.called else None
        return answer, started

    def test_no_choice_starts_the_newest(self):
        self.assertEqual(self.launch(), ({"dcc": "maya", "launched": True}, self.maya_2026))

    def test_no_choice_starts_the_exe_of_the_config(self):
        self.config_exe.return_value = self.maya_2025
        self.assertEqual(self.launch()[1], self.maya_2025)

    def test_project_version_wins_over_the_config(self):
        self.settings = {"software_versions": {"maya": "2025"}}
        self.config_exe.return_value = self.maya_2026
        self.assertEqual(self.launch()[1], self.maya_2025)

    def test_missing_version_starts_nothing(self):
        self.settings = {"software_versions": {"maya": "2024"}}
        answer, exe = self.launch()
        self.assertIsNone(exe)
        self.assertEqual(
            answer, {"dcc": "maya", "launched": False, "missing_version": "2024", "installed": ["2026", "2025"]}
        )

    def test_another_version_this_time(self):
        self.settings = {"software_versions": {"maya": "2024"}}
        answer, exe = self.launch(version="2025")
        self.assertEqual((answer["launched"], exe), (True, self.maya_2025))

    def test_empty_scene_gets_the_frame_rate_of_the_project(self):
        self.settings = {"fps": 25}
        self.launch()
        self.assertEqual(self.start.call_args.args[1]["FLUX_FPS"], "25")

    def test_background_tools_use_the_project_version(self):
        for exe in (self.maya_2025, self.maya_2026):
            Path(exe).with_name("mayapy.exe").write_bytes(b"")
        self.assertEqual(api.find_next_to("maya", "mayapy.exe"), Path(self.maya_2026).with_name("mayapy.exe"))
        self.settings = {"software_versions": {"maya": "2025"}}
        self.assertEqual(api.find_next_to("maya", "mayapy.exe"), Path(self.maya_2025).with_name("mayapy.exe"))
        self.assertEqual(api.resolve_exe("maya"), self.maya_2025)

    def test_hython_of_a_missing_version_runs_nothing(self):
        self.settings = {"software_versions": {"houdini": "21.0"}}
        run = self.patch("features.folder_manager.api.run_offline")
        answer = folders_door.run_hython("result = {}")
        self.assertFalse(answer["ok"])
        self.assertIn("houdini 21.0 is not installed", answer["error"])
        run.assert_not_called()

    def test_installed_versions(self):
        versions = api.installed_versions()
        self.assertEqual(versions["maya"], ["2026", "2025"])
        self.assertEqual(set(versions), set(api.DCC_FRONTEND_KEYS))


if __name__ == "__main__":
    unittest.main()
