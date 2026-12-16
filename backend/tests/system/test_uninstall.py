# FLUX uninstaller through the system door (engine in bricks/flux_system): what FLUX added to
# the DCCs goes, the user's own content stays. Every path lives in a temp dir.

from __future__ import annotations

import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dcc import api as dcc_api
from dcc.houdini import autostart as houdini
from features.system import api as system_api

BLOCK = f"{houdini._BLOCK_BEGIN}\nimport flux_houdini_server\n{houdini._BLOCK_END}\n"


def _write(p: Path, text: str = "x") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class HoudiniPurge(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.docs = Path(tmp.name) / "docs"
        for target, value in (("pathlib.Path.home", self.home),
                              ("dcc.houdini.autostart._get_documents_dir", self.docs)):
            p = mock.patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        env = mock.patch.dict("os.environ", {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        import os
        os.environ.pop("HOUDINI_USER_PREF_DIR", None)

    def test_flux_only_files_go_user_content_stays(self) -> None:
        prefs = self.home / "houdini22.0"
        only_flux = _write(prefs / "scripts" / "123.py", "\n" + BLOCK)
        mixed = _write(prefs / "scripts" / "456.py", "print('mine')\n" + BLOCK)
        rc = _write(prefs / "python3.13libs" / "pythonrc.py", BLOCK)
        server = _write(prefs / "scripts" / "flux_houdini_server.py")
        pkg = _write(prefs / "packages" / "flux.json", "{}")
        hda = _write(prefs / "otls" / "flux_importer.hda")
        bak = _write(prefs / "otls" / "backup" / "flux_importer_bak1.hda")
        user_hda = _write(prefs / "otls" / "my_tool.hda")
        shelf = _write(prefs / "toolbar" / "Flux.shelf")
        _write(prefs / "jump.pref", "$FLUX/\n$FLUX/DOSSIER_PROJETS/\nD:/mine/\n")

        self.assertIn(prefs, houdini.all_user_prefs_dirs())
        self.assertTrue(houdini.find_traces(prefs))
        houdini.purge_prefs_dir(prefs)

        for gone in (only_flux, rc, server, pkg, hda, bak, shelf):
            self.assertFalse(gone.exists(), gone)
        self.assertEqual(mixed.read_text(encoding="utf-8").strip(), "print('mine')")
        self.assertTrue(user_hda.exists())
        self.assertEqual((prefs / "jump.pref").read_text(encoding="utf-8").strip(), "D:/mine/")
        # Folders FLUX created and left empty are gone; the user's ones stay.
        self.assertFalse((prefs / "packages").exists())
        self.assertFalse((prefs / "python3.13libs").exists())
        self.assertTrue((prefs / "otls").exists())
        self.assertEqual(houdini.find_traces(prefs), [])

    def test_every_version_and_root_is_in_the_plan(self) -> None:
        a = _write(self.home / "houdini21.0" / "scripts" / "123.py", BLOCK)
        b = _write(self.docs / "houdini20.5" / "scripts" / "123.py", BLOCK)
        _write(self.home / "houdini_not_a_version" / "scripts" / "123.py", BLOCK)
        with _quiet_plan():
            labels = [row["label"] for row in system_api.uninstall_plan()["remove"]]
        self.assertTrue(any(str(a.parents[1]) in label for label in labels), labels)
        self.assertTrue(any(str(b.parents[1]) in label for label in labels), labels)
        self.assertFalse(any("houdini_not_a_version" in label for label in labels))
        self.assertTrue(a.exists())


class StartupFilesAndSteps(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_painter_edited_preset_is_kept(self) -> None:
        from dcc.substance_painter import presets
        bundled = self.root / "bundled"
        dest = self.root / "painter"
        _write(bundled / "FLUX_A.spexp", "a")
        _write(bundled / "FLUX_B.spexp", "b")
        same = _write(dest / "FLUX_A.spexp", "a")
        edited = _write(dest / "FLUX_B.spexp", "edited by the artist")
        with mock.patch.object(presets, "_BUNDLED_DIR", bundled), \
             mock.patch.object(presets, "painter_presets_dir", return_value=dest):
            removed = presets.remove_presets()
        self.assertEqual(removed, [str(same)])
        self.assertTrue(edited.exists())

    def test_plan_lists_what_is_kept(self) -> None:
        with mock.patch("dcc.houdini.autostart.all_user_prefs_dirs", return_value=[]), _quiet_plan():
            result = system_api.uninstall_plan()
        self.assertEqual(result["remove"], [])
        self.assertTrue(any("Python" in k for k in result["keep"]))

    def test_cleanup_cli_exits_zero_when_a_step_fails(self) -> None:
        broken = mock.Mock()
        broken.uninstall.side_effect = RuntimeError("boom")
        broken.all_user_prefs_dirs.return_value = []
        with mock.patch("dcc.api.autostart", return_value=broken), \
             mock.patch("dcc.api.startup_files", return_value=[]), \
             mock.patch("dcc.api.painter_remove_presets", return_value=[]), \
             mock.patch("dcc.api.marvelous_pylib_dir", return_value=self.root / "pylib"), \
             mock.patch("dcc.api.documents_dir", return_value=self.root / "docs"), \
             mock.patch("features.shelf_manager.api.installed_dcc_versions", return_value=[]), \
             mock.patch("features.shelf_manager.api.zbrush_versions", return_value=[]), \
             mock.patch.object(system_api, "temp_traces", return_value=[]), \
             mock.patch("sys.stdout"):
            self.assertEqual(system_api.run_cleanup_cli(), 0)
        broken.uninstall.assert_called()


def _quiet_plan() -> contextlib.ExitStack:
    """Every plan source but Houdini answers "nothing installed"."""
    stack = contextlib.ExitStack()
    idle = mock.Mock()
    idle.is_installed.return_value = False
    real_autostart = dcc_api.autostart
    stack.enter_context(mock.patch(
        "dcc.api.autostart", side_effect=lambda key: real_autostart(key) if key == "houdini" else idle))
    stack.enter_context(mock.patch("features.shelf_manager.api.installed_dcc_versions", return_value=[]))
    stack.enter_context(mock.patch("features.shelf_manager.api.zbrush_versions", return_value=[]))
    stack.enter_context(mock.patch("dcc.substance_painter.presets.find_installed_presets", return_value=[]))
    stack.enter_context(mock.patch.object(system_api, "app_data_dirs", return_value=[]))
    stack.enter_context(mock.patch.object(system_api, "temp_traces", return_value=[]))
    return stack

if __name__ == "__main__":
    unittest.main()
