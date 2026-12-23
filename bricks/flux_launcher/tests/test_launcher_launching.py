"""Launching: clean environment, safe cmd.exe line, frame range of an empty scene, default scene, bridges."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_launcher.core.command_line import UnsafeArgumentError, clean_environment, start_command
from flux_launcher.core.ports import NO_EMPTY_SCENE_START, EmptySceneStart, NoCustomPaths, no_default_scene
from flux_launcher.infrastructure import detached_process
from flux_launcher.services.bridges import install_all_bridges
from flux_launcher.services.detection import Detector
from flux_launcher.services.launching import Launcher


class ChosenPaths(NoCustomPaths):
    def __init__(self, exe):
        self.exe = exe

    def get(self, launcher_key):
        return self.exe


class CommandLine(unittest.TestCase):
    def test_runtime_variables_and_windows_home_are_removed(self):
        environ = {"PYTHONPATH": "x", "_MEIPASS": "y", "PYTHONUSERBASE": "z", "HOME": "/h", "PATH": "p"}
        self.assertEqual(clean_environment(environ, windows=True), {"PATH": "p"})
        self.assertEqual(clean_environment(environ, windows=False), {"HOME": "/h", "PATH": "p"})

    def test_the_key_log_an_antivirus_sets_in_flux_is_removed(self):
        environ = {"SSLKEYLOGFILE": r"\\.\aswMonFltProxy\1", "PATH": "p"}
        self.assertEqual(clean_environment(environ, windows=True), {"PATH": "p"})

    def test_every_argument_is_quoted(self):
        command = start_command([r"C:\Program Files\Maya\bin\maya.exe", r"D:\prod\shot 010.ma"])
        self.assertEqual(command, r'start "" "C:\Program Files\Maya\bin\maya.exe" "D:\prod\shot 010.ma"')

    def test_quote_percent_and_new_line_are_refused(self):
        for scene in (r'D:\a" & calc.exe & ".ma', r"D:\%USERPROFILE%\a.ma", "D:\\a\n.ma"):
            with self.assertRaises(UnsafeArgumentError):
                start_command(["maya.exe", scene])

    def test_windows_start_goes_through_cmd_detached(self):
        with (
            mock.patch.object(detached_process.os, "name", "nt"),
            mock.patch.object(detached_process.subprocess, "Popen") as popen,
        ):
            detached_process.start_detached(["maya.exe"], {"PATH": "p"})
        self.assertEqual(popen.call_args.args[0], 'start "" "maya.exe"')
        self.assertTrue(popen.call_args.kwargs["shell"])
        self.assertEqual(popen.call_args.kwargs["env"], {"PATH": "p"})


class Launching(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        folder = Path(self._tmp.name)
        self.exe = str(folder / "app.exe")
        Path(self.exe).write_bytes(b"")
        self.script = folder / "flux_frame_range.mel"
        self.script.write_text("", encoding="utf-8")
        self.started = []
        # Install folders under the temp folder: the machine's real DCCs are never found.
        self.no_installs = {"PROGRAMW6432": str(folder / "PF"), "PROGRAMFILES": str(folder / "PF")}

    def start(self, arguments, environment):
        self.started.append((arguments, environment))

    def launcher(self, empty_scene_start=NO_EMPTY_SCENE_START, default_scene=no_default_scene, exe=None):
        detector = Detector(ChosenPaths(exe or self.exe), self.no_installs)
        return Launcher(detector, self.start, {"PYTHONPATH": "leak"}, empty_scene_start, default_scene)

    def frame_range(self, script=None, fps=None):
        return EmptySceneStart({"maya": ("-script", str(script or self.script))}, 1001, 1050, fps)

    def test_empty_maya_runs_the_frame_range_script(self):
        self.assertTrue(self.launcher(self.frame_range()).launch_dcc("maya"))
        arguments, environment = self.started[0]
        self.assertEqual(arguments, [self.exe, "-script", str(self.script)])
        self.assertEqual((environment["FLUX_FRAME_START"], environment["FLUX_FRAME_END"]), ("1001", "1050"))
        self.assertNotIn("PYTHONPATH", environment)
        self.assertNotIn("FLUX_FPS", environment)

    def test_empty_maya_gets_the_frame_rate(self):
        for fps, sent in ((25, "25"), (24.0, "24"), (23.976, "23.976")):
            self.assertTrue(self.launcher(self.frame_range(fps=fps)).launch_dcc("maya"))
            self.assertEqual(self.started[-1][1]["FLUX_FPS"], sent)

    def test_scene_keeps_its_own_range(self):
        self.assertTrue(self.launcher(self.frame_range()).launch_dcc("maya", r"D:\prod\render.ma"))
        arguments, environment = self.started[0]
        self.assertEqual(arguments, [self.exe, r"D:\prod\render.ma"])
        self.assertNotIn("FLUX_FRAME_START", environment)

    def test_missing_script_starts_normally(self):
        self.assertTrue(self.launcher(self.frame_range(Path(self._tmp.name) / "gone.mel")).launch_dcc("maya"))
        self.assertEqual(self.started[0][0], [self.exe])

    def test_default_scene_when_none_given(self):
        launcher = self.launcher(self.frame_range(), default_scene=lambda key, exe: "Host.uproject")
        self.assertTrue(launcher.launch_dcc("maya"))
        self.assertEqual(self.started[0][0], [self.exe, "Host.uproject"])

    def test_no_exe_is_false(self):
        self.assertFalse(self.launcher(exe=os.path.join(self._tmp.name, "none.exe")).launch_dcc("nuke"))
        self.assertEqual(self.started, [])

    def test_start_failure_is_false(self):
        def refuse(arguments, environment):
            raise UnsafeArgumentError("quote")

        launcher = Launcher(
            Detector(ChosenPaths(self.exe), self.no_installs), refuse, {}, NO_EMPTY_SCENE_START, no_default_scene
        )
        self.assertFalse(launcher.launch_dcc("maya", 'a".ma'))

    def test_launch_exe_cleans_the_environment(self):
        self.assertTrue(self.launcher().launch_exe(r"C:\Max\3dsmax.exe"))
        self.assertEqual(self.started[0], ([r"C:\Max\3dsmax.exe"], {}))


class Installer:
    def __init__(self, answer=None, error=None):
        self.answer = answer
        self.error = error
        self.calls = []

    def install(self, exe):
        self.calls.append(exe)
        if self.error:
            raise self.error
        return self.answer


class InstallAllBridges(unittest.TestCase):
    def test_installed_ok_missing_skipped_failure_reported(self):
        maya = Installer({"success": True, "message": "userSetup.py ok"})
        nuke = Installer({"success": False, "message": "init.py verrouille"})
        mari = Installer({"success": True})
        houdini = Installer(error=RuntimeError("boom"))
        installed = {"maya": r"C:\Maya2025\bin\maya.exe", "nuke": r"C:\Nuke\Nuke15.exe", "houdini": r"C:\H\h.exe"}

        reports = install_all_bridges(installed, {"maya": maya, "nuke": nuke, "mari": mari, "houdini": houdini})
        by_dcc = {report["dcc"]: report for report in reports}

        self.assertEqual(by_dcc["maya"]["status"], "ok")
        self.assertEqual(maya.calls, [r"C:\Maya2025\bin\maya.exe"])
        self.assertEqual(by_dcc["nuke"], {"dcc": "nuke", "status": "error", "message": "init.py verrouille"})
        self.assertEqual(by_dcc["mari"]["status"], "skip")
        self.assertEqual(mari.calls, [])
        self.assertEqual(by_dcc["houdini"]["status"], "error")
        self.assertIn("boom", by_dcc["houdini"]["message"])

    def test_photoshop_library_only_when_installed(self):
        library = mock.Mock(return_value={"ok": True, "message": "deja installe"})
        self.assertEqual(
            install_all_bridges({"photoshop": r"C:\PS\Photoshop.exe"}, {}, library),
            [{"dcc": "photoshop", "status": "ok", "message": "deja installe"}],
        )
        absent = mock.Mock()
        self.assertEqual(install_all_bridges({}, {}, absent)[0]["status"], "skip")
        absent.assert_not_called()

    def test_photoshop_failure_reported(self):
        library = mock.Mock(return_value={"ok": False, "message": "pip absent"})
        self.assertEqual(install_all_bridges({"photoshop": "x"}, {}, library)[0]["status"], "error")


if __name__ == "__main__":
    unittest.main()
