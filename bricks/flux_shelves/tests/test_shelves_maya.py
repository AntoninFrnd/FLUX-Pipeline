"""Maya: one FLUX shelf from the ticked tools, the saved selection, the refresh at start, the uninstall traces."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_shelves.core.maya_tools import selection_from_prefs, shelf_body
from flux_shelves.infrastructure.user_dirs import UserDirs
from flux_shelves.services.maya_shelf import MayaShelf


class DictPrefs(dict):
    def set(self, key, value):
        self[key] = value


class MayaShelfTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.sources = root / "sources"
        (self.sources / "icons").mkdir(parents=True)
        (self.sources / "icons" / "flux_anim.png").write_bytes(b"png")
        (self.sources / "shelf_FluxAnimTool.mel").write_text("global proc a() {\n    shelfButton -l ANIM;\n}\n")
        (self.sources / "shelf_FluxPipeline.mel").write_text("global proc p() {\n    shelfButton -l MAJ;\n}\n")
        # Program Files roots in the temp folder: the real Maya install must never be found.
        environment = {
            "MAYA_APP_DIR": str(root / "maya"),
            "PROGRAMFILES": str(root / "pf"),
            "PROGRAMFILES(X86)": str(root / "pf86"),
        }
        self.dirs = UserDirs(environment=environment, documents=root / "docs", home=root)
        self.prefs = DictPrefs()
        self.shelf = MayaShelf(prefs=self.prefs, dirs=self.dirs, sources=self.sources)
        self.shelf_dir = root / "maya" / "2025" / "prefs" / "shelves"

    def test_the_pipeline_button_is_always_on_the_shelf(self):
        for ids in ([], ["flux_anim"], ["flux_anim", "adam_rig", "unknown"]):
            mel = self.shelf.build_mel(ids)
            self.assertEqual(mel.count("shelfButton -l MAJ;"), 1, ids)
            self.assertTrue(mel.rstrip().endswith("}"))
        self.assertIn("// ── ANIM ──", self.shelf.build_mel(["flux_anim"]))

    def test_selection_saved_before_the_rigs_gets_them_ticked(self):
        self.assertEqual(selection_from_prefs(["flux_anim"], None), ["flux_anim", "cam_rig", "light_rig"])
        self.assertEqual(selection_from_prefs(None, None), ["flux_anim", "adam_rig", "cam_rig", "light_rig"])
        self.shelf.save_selection(["adam_rig", "nope"])
        self.assertEqual(self.shelf.selection(), ["adam_rig"])
        self.prefs["maya_shelf_tools"] = []
        self.assertEqual(self.shelf.selection(), [])

    def test_install_writes_shelf_and_icons_then_remove(self):
        ok, message = self.shelf.install("2025", ["flux_anim"])
        self.assertTrue(ok, message)
        self.assertIn("(1 tool(s))", message)
        self.assertTrue((self.shelf_dir / "shelf_Flux.mel").is_file())
        self.assertTrue((self.shelf_dir.parent / "icons" / "flux_anim.png").is_file())
        self.assertTrue(self.shelf.is_installed("2025"))
        self.assertEqual(self.prefs["maya_shelf_tools"], ["flux_anim"])
        self.assertEqual(self.dirs.maya_versions(), ["2025"])
        self.assertTrue(self.shelf.remove("2025")[0])
        self.assertFalse(self.shelf.is_installed("2025"))

    def test_refresh_rewrites_only_a_drifted_shelf(self):
        self.assertIsNone(self.shelf.refresh("2025"))
        self.shelf.install("2025", ["flux_anim"])
        self.assertIsNone(self.shelf.refresh("2025"))
        (self.shelf_dir / "shelf_Flux.mel").write_text("old")
        row = self.shelf.refresh("2025")
        self.assertTrue(row["ok"])
        self.assertEqual(
            (self.shelf_dir / "shelf_Flux.mel").read_text(encoding="utf-8"), self.shelf.build_mel(["flux_anim"])
        )

    def test_uninstall_traces_leave_the_artist_shelves(self):
        self.shelf.install("2025", ["flux_anim"])
        (self.shelf_dir / "shelf_Flux_old.mel").write_text("x")
        (self.shelf_dir / "shelf_MyRig.mel").write_text("x")
        names = sorted(p.name for p in self.shelf.find_traces("2025"))
        self.assertEqual(names, ["flux_anim.png", "shelf_Flux.mel", "shelf_Flux_old.mel"])
        self.assertEqual(len(self.shelf.remove_traces("2025")), 3)
        self.assertTrue((self.shelf_dir / "shelf_MyRig.mel").is_file())

    def test_shelf_body_is_between_the_braces(self):
        self.assertEqual(shelf_body("global proc x() {\nA\n}"), "A")
        self.assertEqual(shelf_body("no braces"), "")


if __name__ == "__main__":
    unittest.main()
