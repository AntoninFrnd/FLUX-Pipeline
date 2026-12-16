"""Old FLUX files (only FLUX's own, deleted only when a fresh scan lists them), the ZBrush UI kept and given back,
and the per-DCC entry with its command line."""

from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from flux_shelves.infrastructure.standalone import NoBridges, NoHoudini, no_build
from flux_shelves.infrastructure.user_dirs import UserDirs
from flux_shelves.services.houdini_hdas import HoudiniHdas
from flux_shelves.services.kit import assemble
from flux_shelves.services.stale_files import StaleFiles
from flux_shelves.services.zbrush_ui import ZBrushUi
from flux_shelves.ui.cli import main


def _hda(path, flux=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"INDX ... Sop/flux_importer ..." if flux else b"INDX ... Sop/my_tool ...")
    return path


class ActiveHoudini(NoHoudini):
    def __init__(self, home):
        self.home, self.sent = home, []

    def run(self, code, timeout):
        self.sent.append(code)
        if self.home is None:
            return {"ok": False}
        return {"ok": True, "result": [str(self.home), "22.0"]}


class HoudiniScan(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home" / "houdini22.0" / "otls"
        self.docs = self.root / "docs" / "houdini22.0" / "otls"
        self.staging = self.root / "staging"
        for folder in (self.home, self.docs):
            _hda(folder / "flux_importer.hda")
        _hda(self.docs / "flux_shot_switch.hda")
        _hda(self.docs / "backup" / "flux_importer_bak1.hda")
        _hda(self.docs / "sop_artist_tool.hda", flux=False)
        _hda(self.docs / "flux_my_own.hda", flux=False)
        _hda(self.staging / "flux_old_name.hda")
        self.dirs = UserDirs(environment={}, documents=self.root / "docs", home=self.root / "home")

    def stale(self, active):
        houdini = ActiveHoudini(active.parent if active else None)
        hdas = HoudiniHdas(houdini=houdini, build_hda=no_build, dirs=self.dirs, staging=self.staging)
        return StaleFiles(hdas=hdas, maya_shelf_dir=None, houdini=houdini), houdini

    def scan(self, active):
        stale, _ = self.stale(active)
        return {Path(i["path"]).relative_to(self.root).as_posix(): i["reason"] for i in stale.scan("Houdini", "22.0")}

    def test_reasons_with_the_running_houdini_known(self):
        got = self.scan(self.docs)
        self.assertIn("copie en double", got["home/houdini22.0/otls/flux_importer.hda"])
        self.assertIn("n'existe plus", got["docs/houdini22.0/otls/flux_shot_switch.hda"])
        self.assertIn("sauvegarde", got["docs/houdini22.0/otls/backup/flux_importer_bak1.hda"])
        self.assertIn("hors ligne", got["staging/flux_old_name.hda"])
        for kept in ("flux_importer.hda", "sop_artist_tool.hda", "flux_my_own.hda"):
            self.assertNotIn("docs/houdini22.0/otls/" + kept, got)

    def test_houdini_closed_never_calls_a_copy_duplicate(self):
        got = self.scan(None)
        self.assertNotIn("home/houdini22.0/otls/flux_importer.hda", got)
        self.assertIn("docs/houdini22.0/otls/flux_shot_switch.hda", got)

    def test_remove_only_what_a_fresh_scan_lists(self):
        stale, houdini = self.stale(self.docs)
        duplicate = self.home / "flux_importer.hda"
        artist = self.docs / "sop_artist_tool.hda"
        backup = self.docs / "backup" / "flux_importer_bak1.hda"
        outcome = stale.remove("Houdini", "22.0", [str(duplicate), str(artist), str(backup)])
        self.assertFalse(duplicate.exists())
        self.assertTrue(artist.exists())
        self.assertEqual(outcome["skipped"], [str(artist)])
        self.assertEqual(len(outcome["removed"]), 2)
        self.assertFalse((self.docs / "backup").exists())
        self.assertIn("uninstallFile", houdini.sent[-1])

    def test_older_maya_shelves_only(self):
        shelves = self.root / "shelves"
        shelves.mkdir()
        for name in ("shelf_Flux.mel", "shelf_Flux_old.mel", "shelf_FluxPipeline.mel", "shelf_MyRig.mel"):
            (shelves / name).write_text("// x")
        stale = StaleFiles(hdas=self.stale(None)[0].hdas, maya_shelf_dir=shelves, houdini=NoHoudini())
        self.assertEqual(
            sorted(Path(i["path"]).name for i in stale.scan("Maya", "2024")),
            ["shelf_FluxPipeline.mel", "shelf_Flux_old.mel"],
        )
        self.assertEqual(stale.scan("ZBrush", "2024"), [])


class ZBrushUiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data_dir = Path(tmp.name) / "Maxon ZBrush 2026_ABCD"
        (self.data_dir / "ZStartup").mkdir(parents=True)
        source = Path(tmp.name) / "flux_ui_zbrush.cfg"
        source.write_bytes(b"FLUX-UI")
        self.ui = ZBrushUi(data_dirs=lambda: [self.data_dir], source=source, install_bridge=lambda: (True, "ok"))
        self.cfg = self.data_dir / "ZStartup" / "CustomUserInterface2026.cfg"

    def test_install_keeps_the_artist_ui_and_remove_restores_it(self):
        self.cfg.write_bytes(b"MY-UI")
        self.assertEqual(self.ui.versions(), ["2026"])
        self.assertFalse(self.ui.is_installed("2026"))
        ok, message = self.ui.install("2026")
        self.assertTrue(ok, message)
        self.assertIn("bridge FLUX", message)
        self.assertEqual(self.cfg.read_bytes(), b"FLUX-UI")
        self.assertTrue(self.ui.is_installed("2026"))
        self.ui.install("2026")  # a reinstall keeps the first backup
        self.assertTrue(self.ui.remove("2026")[0])
        self.assertEqual(self.cfg.read_bytes(), b"MY-UI")

    def test_fresh_install_then_remove_leaves_default_ui(self):
        self.assertTrue(self.ui.install("2026")[0])
        self.assertTrue(self.ui.remove("2026")[0])
        self.assertFalse(self.cfg.exists())
        self.assertFalse(self.ui.remove("2026")[0])
        self.assertFalse(self.ui.install("2019")[0])


class StandaloneTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "res" / "maya").mkdir(parents=True)
        (self.root / "res" / "houdini").mkdir()
        (self.root / "res" / "houdini" / "Flux.shelf").write_text("<shelf/>")

    def test_alone_unreal_and_zbrush_need_the_backend(self):
        dirs = UserDirs(environment={}, documents=self.root / "docs", home=self.root)
        kit = assemble(
            prefs={},
            houdini=NoHoudini(),
            build_hda=no_build,
            bridges=NoBridges(),
            dirs=dirs,
            resources=self.root / "res",
            staging=self.root / "staging",
        )
        self.assertEqual(kit.shelves.versions("Unreal"), [])
        self.assertFalse(kit.shelves.install("Unreal", "5.6")[0])
        self.assertFalse(kit.shelves.install("Blender", "4.4")[0])
        self.assertEqual(kit.shelves.reconcile(), {"maya": [], "houdini": []})

    def test_cli_prints_the_maya_tools(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--resources", str(self.root / "res"), "--prefs", str(self.root / "p.json"), "tools"])
        self.assertEqual(code, 0)
        self.assertIn('"flux_anim"', out.getvalue())


if __name__ == "__main__":
    unittest.main()
