"""The uninstall plan and cleanup with fake DCC drivers: one failing step never stops the others."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_system.services.uninstaller import AUTOSTART_LABELS, Uninstaller


class FakeDriver:
    def __init__(self, installed=False, fails=False):
        self.installed = installed
        self.fails = fails
        self.uninstalled = False

    def is_installed(self, exe):
        return self.installed

    def get_startup_file(self, exe):
        return None

    def uninstall(self, exe):
        if self.fails:
            raise RuntimeError("boom")
        self.uninstalled = True
        return {"success": True}


class FakeHoudini:
    def __init__(self, prefs):
        self.prefs = prefs
        self.purged = []

    def all_user_prefs_dirs(self):
        return self.prefs

    def find_traces(self, prefs):
        return [prefs / "scripts" / "123.py"]

    def purge_prefs_dir(self, prefs):
        self.purged.append(prefs)
        return [str(prefs)]


class FakeDcc:
    def __init__(self, root, drivers=None, startup=()):
        self.root = root
        self.drivers = drivers or {}
        self.startup = list(startup)
        self.houdini_driver = FakeHoudini([root / "houdini21.0", root / "houdini22.0"])

    def autostart(self, dcc_key):
        return self.drivers.setdefault(dcc_key, FakeDriver())

    def houdini(self):
        return self.houdini_driver

    def startup_files(self, dcc_key):
        return self.startup if dcc_key == "maya" else []

    def painter_installed_presets(self):
        return []

    def painter_remove_presets(self):
        return []

    def marvelous_pylib_dir(self):
        return self.root / "pylib"

    def documents_dir(self):
        return self.root / "Documents"


class FakeShelves:
    def installed_dcc_versions(self, dcc):
        return []

    def find_flux_maya_traces(self, version):
        return []

    def remove_flux_maya_traces(self, version):
        return []

    def zbrush_versions(self):
        return []

    def zbrush_ui_is_installed(self, version):
        return False

    def remove_zbrush_ui(self, version):
        return False, ""


def _write(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class UninstallerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.temp_trace = _write(self.root / "tmp" / "flux_bridge.log")

    def uninstaller(self, dcc):
        return Uninstaller(
            dcc=dcc,
            shelves=FakeShelves(),
            exe_path=lambda key: None,
            app_data=lambda: [self.root / "AppData" / "FLUX"],
            temp=lambda: [self.temp_trace],
        )

    def test_one_failing_step_does_not_stop_the_others(self):
        dcc = FakeDcc(self.root, drivers={"maya": FakeDriver(fails=True)})
        report = {row["step"]: row for row in self.uninstaller(dcc).run_cleanup()}
        self.assertFalse(report["maya"]["ok"])
        self.assertEqual(report["maya"]["detail"], "boom")
        self.assertTrue(report["nuke"]["ok"])
        self.assertTrue(dcc.drivers["nuke"].uninstalled)
        self.assertTrue(report["temp"]["ok"])
        self.assertFalse(self.temp_trace.exists())
        self.assertEqual(len(dcc.houdini_driver.purged), 2)

    def test_empty_startup_file_deleted_user_one_kept(self):
        empty = _write(self.root / "2024" / "scripts" / "userSetup.py", "\n\n")
        mine = _write(self.root / "scripts" / "userSetup.py", "import my_rig\n")
        dcc = FakeDcc(self.root, startup=[empty, mine])
        report = {row["step"]: row for row in self.uninstaller(dcc).run_cleanup()}
        self.assertEqual(report["empty_startup_files"]["detail"], [str(empty)])
        self.assertTrue(mine.exists())

    def test_empty_documents_folders_go_full_ones_stay(self):
        _write(self.root / "Documents" / "FLUX" / "kept" / "mine.txt")
        (self.root / "Documents" / "FLUX" / "empty" / "deeper").mkdir(parents=True)
        report = {row["step"]: row for row in self.uninstaller(FakeDcc(self.root)).run_cleanup()}
        self.assertEqual(len(report["documents_flux_dir"]["detail"]), 2)
        self.assertTrue((self.root / "Documents" / "FLUX" / "kept" / "mine.txt").exists())

    def test_plan_lists_traces_and_what_is_kept(self):
        (self.root / "AppData" / "FLUX").mkdir(parents=True)
        dcc = FakeDcc(self.root, drivers={"nuke": FakeDriver(installed=True)})
        plan = self.uninstaller(dcc).plan()
        labels = [row["label"] for row in plan["remove"]]
        self.assertTrue(any(label.startswith("Houdini 21.0") for label in labels))
        self.assertIn(f"{AUTOSTART_LABELS['nuke']} : bridge / autostart", labels)
        self.assertIn("Fichiers temporaires FLUX", labels)
        self.assertTrue(any("Python" in kept for kept in plan["keep"]))
        self.assertTrue(self.temp_trace.exists())

    def test_cli_always_exits_zero(self):
        dcc = FakeDcc(self.root, drivers={"maya": FakeDriver(fails=True)})
        self.assertEqual(self.uninstaller(dcc).run_cleanup_cli(), 0)


if __name__ == "__main__":
    unittest.main()
