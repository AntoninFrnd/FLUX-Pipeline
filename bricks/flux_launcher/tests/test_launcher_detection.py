"""Detection: patterns on every Program Files root, newest first, priority groups, registry, overrides."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_launcher.core.install_patterns import pattern_groups, program_files_roots, version_key, version_name
from flux_launcher.infrastructure import install_scan
from flux_launcher.infrastructure.file_version import file_version
from flux_launcher.services import detection
from flux_launcher.services.detection import Detector, VersionNotInstalledError


def no_installs(folder: Path) -> dict:
    """An environment whose install folders are all under *folder* (empty unless a test fills it)."""
    return {"PROGRAMW6432": str(folder / "PF"), "PROGRAMFILES": str(folder / "PF"), "LOCALAPPDATA": str(folder / "L")}


def touch(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return os.path.normpath(str(path))


class MemoryPaths:
    """Chosen exe paths kept in a dict."""

    def __init__(self, chosen=None):
        self.chosen = dict(chosen or {})

    def get(self, launcher_key):
        return self.chosen.get(launcher_key)

    def set(self, launcher_key, path):
        self.chosen[launcher_key] = path


class InstallPatterns(unittest.TestCase):
    def test_version_order(self):
        photoshops = [
            r"C:\PF\Adobe\Adobe Photoshop CC 2019\Photoshop.exe",
            r"C:\PF\Adobe\Adobe Photoshop 2025\Photoshop.exe",
            r"C:\PF\Adobe\Adobe Photoshop 2023\Photoshop.exe",
        ]
        self.assertIn("2025", sorted(photoshops, key=version_key, reverse=True)[0])
        self.assertGreater(
            version_key(r"C:\H\Houdini 20.5.332\bin\houdini.exe"), version_key(r"C:\H\Houdini 20.0.751\bin\houdini.exe")
        )
        self.assertGreater(version_key(r"C:\Maya2025\bin\maya.exe"), version_key(r"C:\Maya2024\bin\maya.exe"))

    def test_version_name(self):
        names = {
            r"C:\Program Files\Autodesk\Maya2025\bin\maya.exe": "2025",
            r"C:\Program Files\Side Effects Software\Houdini 22.0.474\bin\houdini.exe": "22.0.474",
            r"C:\Program Files\Epic Games\UE_5.7\Engine\Binaries\Win64\UnrealEditor.exe": "5.7",
            r"C:\Program Files (x86)\Steam\steamapps\common\Substance 3D Painter 2022\Painter.exe": "2022",
            r"C:\Program Files (x86)\Adobe\Adobe Substance 3D Painter\Painter.exe": "",
        }
        for path, name in names.items():
            self.assertEqual(version_name(path), name, path)

    def test_unreal_version_from_its_engine_folder(self):
        editors = [
            r"C:\Epic\UE_5.4\Engine\Binaries\Win64\UnrealEditor.exe",
            r"D:\Epic\UE_5.6\Engine\Binaries\Win64\UnrealEditor.exe",
        ]
        self.assertIn("UE_5.6", sorted(editors, key=version_key, reverse=True)[0])

    def test_roots_deduplicated_64_bit_first(self):
        environ = {
            "PROGRAMFILES": r"C:\Program Files (x86)",
            "PROGRAMW6432": r"C:\Program Files",
            "PROGRAMFILES(X86)": r"C:\Program Files (x86)",
        }
        self.assertEqual(program_files_roots(environ), [r"C:\Program Files", r"C:\Program Files (x86)"])

    def test_maya_pattern_on_every_root(self):
        environ = {"PROGRAMFILES": r"D:\PF86", "PROGRAMW6432": r"D:\PF", "PROGRAMFILES(X86)": r"D:\PF86"}
        self.assertEqual(
            pattern_groups(environ)["Maya"],
            [[r"D:\PF\Autodesk\Maya*\bin\maya.exe", r"D:\PF86\Autodesk\Maya*\bin\maya.exe"]],
        )


class Candidates(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.environ = no_installs(self.root)
        detection._reported_missing.clear()

    def detector(self, chosen=None, registry=None):
        return Detector(MemoryPaths(chosen), self.environ, lambda key: list((registry or {}).get(key, [])))

    def test_newest_install_first(self):
        old = touch(self.root / "PF" / "Autodesk" / "Maya2024" / "bin" / "maya.exe")
        new = touch(self.root / "PF" / "Autodesk" / "Maya2025" / "bin" / "maya.exe")
        self.assertEqual(self.detector().candidates("maya"), [new, old])

    def test_registry_install_outside_program_files(self):
        exe = touch(self.root / "Apps" / "Maya2025" / "bin" / "maya.exe")
        gone = str(self.root / "gone" / "maya.exe")
        self.assertEqual(self.detector(registry={"maya": [exe, gone]}).candidates("maya"), [exe])

    def test_priority_group_beats_newer_legacy_install(self):
        adobe = touch(self.root / "PF" / "Adobe" / "Adobe Substance 3D Painter" / "Adobe Substance 3D Painter.exe")
        legacy = touch(self.root / "PF" / "Allegorithmic" / "Substance Painter 2021" / "Substance Painter.exe")
        self.assertEqual(self.detector().candidates("substance_painter"), [adobe, legacy])

    def test_unknown_key_has_no_candidate(self):
        self.assertEqual(self.detector().candidates("blender"), [])

    def test_chosen_exe_wins(self):
        touch(self.root / "PF" / "Autodesk" / "Maya2025" / "bin" / "maya.exe")
        chosen = touch(self.root / "custom" / "maya.exe")
        detector = self.detector(chosen={"maya": chosen})
        self.assertEqual(detector.installed()["maya"], chosen)
        self.assertEqual(detector.resolve("maya"), chosen)

    def test_missing_chosen_exe_warns_once_and_falls_back(self):
        exe = touch(self.root / "PF" / "Autodesk" / "Maya2025" / "bin" / "maya.exe")
        missing = str(self.root / "Maya2023" / "bin" / "maya.exe")
        detector = self.detector(chosen={"maya": missing})
        with self.assertLogs(detection.log.name, level="WARNING") as logs:
            self.assertEqual(detector.installed(), {"maya": exe})
            detector.installed()
        self.assertEqual(sum(missing in line for line in logs.output), 1)

    def test_find_and_remember_saves_the_best(self):
        exe = touch(self.root / "PF" / "Autodesk" / "Maya2025" / "bin" / "maya.exe")
        paths = MemoryPaths()
        self.assertEqual(Detector(paths, self.environ, lambda key: []).find_and_remember("maya"), exe)
        self.assertEqual(paths.chosen, {"maya": exe})

    def test_detecting_again_keeps_the_chosen_exe(self):
        older = touch(self.root / "PF" / "Autodesk" / "Maya2025" / "bin" / "maya.exe")
        touch(self.root / "PF" / "Autodesk" / "Maya2026" / "bin" / "maya.exe")
        paths = MemoryPaths({"maya": older})
        self.assertEqual(Detector(paths, self.environ, lambda key: []).find_and_remember("maya"), older)
        self.assertEqual(paths.chosen, {"maya": older})

    def test_versions_and_the_one_asked_for(self):
        older = touch(self.root / "PF" / "Autodesk" / "Maya2025" / "bin" / "maya.exe")
        newer = touch(self.root / "PF" / "Autodesk" / "Maya2026" / "bin" / "maya.exe")
        by_hand = touch(self.root / "elsewhere" / "Maya2024" / "bin" / "maya.exe")
        detector = Detector(MemoryPaths({"maya": by_hand}), self.environ, lambda key: [])
        self.assertEqual(detector.versions("maya"), {"2024": by_hand, "2026": newer, "2025": older})
        self.assertEqual(detector.resolve_version("maya", "2025"), older)
        with self.assertRaises(VersionNotInstalledError) as missing:
            detector.resolve_version("maya", "2023")
        self.assertEqual((missing.exception.version, missing.exception.installed), ("2023", ["2024", "2026", "2025"]))

    def test_program_next_to_the_exe(self):
        touch(self.root / "PF" / "Side Effects Software" / "Houdini 21.0" / "bin" / "houdini.exe")
        newest = touch(self.root / "PF" / "Side Effects Software" / "Houdini 22.0" / "bin" / "houdini.exe")
        hython = Path(newest).parent / "hython.exe"
        touch(hython)
        self.assertEqual(self.detector().find_next_to("houdini", "hython.exe"), hython)
        self.assertIsNone(self.detector().find_next_to("maya", "mayapy.exe"))

    def test_program_next_to_the_version_asked_for(self):
        for version in ("2025", "2026"):
            touch(self.root / "PF" / "Autodesk" / f"Maya{version}" / "bin" / "maya.exe")
        touch(self.root / "PF" / "Autodesk" / "Maya2026" / "bin" / "mayapy.exe")
        detector = self.detector()
        # Never the mayapy of another version.
        self.assertIsNone(detector.find_next_to("maya", "mayapy.exe", "2025"))
        mayapy = touch(self.root / "PF" / "Autodesk" / "Maya2025" / "bin" / "mayapy.exe")
        self.assertEqual(detector.find_next_to("maya", "mayapy.exe", "2025"), Path(mayapy))
        with self.assertRaises(VersionNotInstalledError):
            detector.find_next_to("maya", "mayapy.exe", "2024")

    def test_version_read_from_the_exe_when_no_folder_names_it(self):
        # Fixed paths: the digits of a temporary folder would be read as a version.
        painter = os.path.normpath("C:/Adobe/Adobe Substance 3D Painter/Adobe Substance 3D Painter.exe")
        steam = os.path.normpath("C:/Steam/Substance 3D Painter 2022/Adobe Substance 3D Painter.exe")
        detector = self.detector(registry={"substance_painter": [painter, steam]})
        with (
            mock.patch.object(detection, "is_file", return_value=True),
            mock.patch.object(detection, "file_version", side_effect={painter: "12.2.1"}.get),
        ):
            self.assertEqual(detector.versions("substance_painter"), {"2022": steam, "12.2.1": painter})
            self.assertEqual(detector.resolve_version("substance_painter", "12.2.1"), painter)


class FileVersion(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows version resource")
    def test_version_of_a_windows_file(self):
        kernel = os.path.join(os.environ["SYSTEMROOT"], "System32", "kernel32.dll")
        windows = sys.getwindowsversion()
        self.assertRegex(file_version(kernel), rf"^{windows.major}\.{windows.minor}\.\d+$")

    def test_file_without_a_version(self):
        self.assertEqual(file_version(__file__), "")
        self.assertEqual(file_version("missing.exe"), "")


class ExeOverride(unittest.TestCase):
    """FLUX_<NAME>_EXE naming an existing file is the only candidate, never remembered."""

    CASES = (("maya", "FLUX_MAYA_EXE"), ("photoshop", "FLUX_PHOTOSHOP_EXE"), ("unreal", "FLUX_UNREAL_EXE"))

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.detected = touch(self.root / "detected.exe")
        self.forced = touch(self.root / "forced.exe")
        detection._reported_missing.clear()

    def detector(self, environ, paths=None):
        return Detector(paths or MemoryPaths(), {**no_installs(self.root), **environ}, lambda key: [self.detected])

    def test_set_and_existing_wins(self):
        for key, variable in self.CASES:
            self.assertEqual(self.detector({variable: self.forced}).candidates(key), [self.forced], key)

    def test_set_but_missing_falls_back_and_warns_once(self):
        for key, variable in self.CASES:
            detector = self.detector({variable: str(self.root / f"{key}_missing.exe")})
            with mock.patch.object(detection.log, "warning") as warning:
                self.assertEqual(detector.candidates(key), [self.detected], key)
                self.assertEqual(detector.candidates(key), [self.detected], key)
            self.assertEqual(warning.call_count, 1, key)

    def test_unset_keeps_detection(self):
        for key, _variable in self.CASES:
            self.assertEqual(self.detector({}).candidates(key), [self.detected], key)

    def test_forced_exe_is_not_remembered(self):
        paths = MemoryPaths()
        self.assertEqual(self.detector({"FLUX_MAYA_EXE": self.forced}, paths).find_and_remember("maya"), self.forced)
        self.assertEqual(paths.chosen, {})


class Registry(unittest.TestCase):
    def test_maya_install_location(self):
        subkeys = {install_scan._MAYA_KEY: ["2025"]}
        values = {(rf"{install_scan._MAYA_KEY}\2025\Setup\InstallPath", "MAYA_INSTALL_LOCATION"): r"D:\Maya2025"}
        with (
            mock.patch.object(install_scan, "_subkeys", side_effect=lambda key: subkeys.get(key, [])),
            mock.patch.object(install_scan, "_value", side_effect=lambda key, name="": values.get((key, name))),
        ):
            self.assertEqual(
                install_scan.registry_candidates("maya"), [os.path.join(r"D:\Maya2025", "bin", "maya.exe")]
            )

    def test_photoshop_application_path_and_app_paths(self):
        subkeys = {install_scan._PHOTOSHOP_KEY: ["120.0"]}
        values = {
            (rf"{install_scan._PHOTOSHOP_KEY}\120.0", "ApplicationPath"): r"C:\PS2019",
            (install_scan._PHOTOSHOP_APP_PATH, ""): r'"C:\PS2025\Photoshop.exe"',
        }
        with (
            mock.patch.object(install_scan, "_subkeys", side_effect=lambda key: subkeys.get(key, [])),
            mock.patch.object(install_scan, "_value", side_effect=lambda key, name="": values.get((key, name))),
        ):
            self.assertEqual(
                install_scan.registry_candidates("photoshop"),
                [os.path.join(r"C:\PS2019", "Photoshop.exe"), r"C:\PS2025\Photoshop.exe"],
            )

    def test_safe_without_winreg(self):
        with mock.patch.object(install_scan, "winreg", None):
            self.assertEqual(install_scan.registry_candidates("maya"), [])
            self.assertEqual(install_scan.registry_candidates("photoshop"), [])

    def test_epic_launcher_engines_on_other_drives(self):
        with tempfile.TemporaryDirectory() as folder:
            installs = Path(folder) / "Epic" / "UnrealEngineLauncher" / "LauncherInstalled.dat"
            installs.parent.mkdir(parents=True)
            listing = {
                "InstallationList": [
                    {"InstallLocation": r"D:\Epic\UE_5.6", "AppName": "UE_5.6"},
                    {"InstallLocation": r"D:\Epic\Fortnite", "AppName": "Fortnite"},
                ]
            }
            installs.write_text(json.dumps(listing), encoding="utf-8")
            found = install_scan.epic_launcher_candidates(Path(folder))
        self.assertEqual(found, [os.path.join(r"D:\Epic\UE_5.6", "Engine", "Binaries", "Win64", "UnrealEditor.exe")])


if __name__ == "__main__":
    unittest.main()
