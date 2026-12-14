"""The launcher door: exe chosen in the FLUX settings, FLUX startup scripts and frame range, nothing started.

The engine rules (detection, quoting, clean environment) are tested in bricks/flux_launcher.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.launcher import api


class LauncherDoor(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.exe = os.path.join(self._tmp.name, "app.exe")
        Path(self.exe).write_bytes(b"")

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


if __name__ == "__main__":
    unittest.main()
