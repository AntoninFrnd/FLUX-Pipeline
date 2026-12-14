# 2026-09-27: renaming a shot / sequence in Production renames it on disk. Only an
# entity without artist files is renamed (publishes carry the name in their files).
# ADR 0097: names are bare numbers, folders under shots/[ep/]seq/shot.

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.folder_manager import seq_shot_creator as ssc
from core.tokens_store import load_tokens, save_tokens
from flux_naming.tokens import build_default_tokens
from features.production import api as rename
from features.production.api import reconcile


def _production() -> dict:
    return {"version": 1, "assets": [], "asset_groups": [],
            "sequences": [{"id": "seq_a", "name": "001"}],
            "shots": [{"id": "sh_1", "seq_id": "seq_a", "name": "0010", "steps": []},
                      {"id": "sh_2", "seq_id": "seq_a", "name": "0020", "steps": []}]}


class RenameSeqShot(unittest.TestCase):
    def setUp(self) -> None:
        self.project = Path(tempfile.mkdtemp(prefix="flux_rename_")) / "proj"
        self.project.mkdir()
        self.addCleanup(shutil.rmtree, self.project.parent, True)
        save_tokens(self.project, build_default_tokens())
        self.patches = [mock.patch.object(ssc, "_write_shot_stage"),
                        mock.patch.object(ssc, "create_sequence_render_scene_async"),
                        mock.patch("features.folder_manager.api.create_sequence_render_scene_async")]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        ssc.create_shot(self.project, 1, 10)
        ssc.create_shot(self.project, 1, 20)
        (self.project / "shots/001/0010/anim/blocking").mkdir(parents=True)
        (self.project / "shots/001/0010/usd").mkdir(exist_ok=True)     # the shot stage (FLUX)
        (self.project / "shots/001/0010/usd/stage.usda").write_text("generated", encoding="utf-8")
        # The render scene of the sequence (ADR 0038, layout ADR 0097) and its backups.
        (self.project / "shots/001/001_render.hip").write_text("lighting work", encoding="utf-8")
        (self.project / "shots/001/backup").mkdir()
        (self.project / "shots/001/backup/001_render_bak1.hip").write_text("old", encoding="utf-8")

    def test_an_empty_shot_is_renamed_on_disk(self) -> None:
        self.assertEqual(rename.rename_blockers(self.project, "shot", "001", "0010"), [])
        prod = _production()
        rename.rename_in_production(prod, "shot", "001", "0010", "0015")
        res = rename.rename_on_disk(self.project, "shot", "001", "0010", "0015")
        self.assertEqual(prod["shots"][0]["name"], "0015")
        self.assertFalse((self.project / "shots/001/0010").exists())
        self.assertTrue((self.project / "shots/001/0015/anim/blocking").is_dir())   # empty folders kept
        self.assertTrue(res["archived"].startswith("ARCHIVE/"))                     # never deleted
        shots = load_tokens(self.project)["shot"]
        self.assertIn("001/0015", shots)
        self.assertNotIn("001/0010", shots)

    def test_a_shot_with_publishes_is_refused(self) -> None:
        pub = self.project / "shots/001/0010/anim/blocking/proj_sq001_sh0010_anim_blocking_main_last.usd"
        pub.write_text("x", encoding="utf-8")
        self.assertEqual(rename.rename_blockers(self.project, "shot", "001", "0010"),
                         ["shots/001/0010/anim/blocking/proj_sq001_sh0010_anim_blocking_main_last.usd"])

    def test_a_sequence_is_renamed_with_its_shots_and_keeps_its_render_scene(self) -> None:
        self.assertEqual(rename.rename_blockers(self.project, "seq", "001"), [])
        prod = _production()
        rename.rename_in_production(prod, "seq", "001", "", "005")
        res = rename.rename_on_disk(self.project, "seq", "001", "", "005")
        self.assertEqual(prod["sequences"][0]["name"], "005")
        for rel in ("shots/005/0010/anim/blocking", "shots/005/0020"):
            self.assertTrue((self.project / rel).is_dir(), rel)
        self.assertFalse((self.project / "shots/001").exists())
        kept = self.project / "shots/005/005_render.hip"
        self.assertEqual(kept.read_text(encoding="utf-8"), "lighting work")
        self.assertTrue((self.project / "shots/005/backup/005_render_bak1.hip").is_file())
        self.assertTrue(any("001" in w for w in res["warnings"]))
        tokens = load_tokens(self.project)
        self.assertIn("005", tokens["seq"])
        self.assertNotIn("001", tokens["seq"])
        self.assertEqual(sorted(tokens["shot"]), ["005/0010", "005/0020"])

    def test_old_publish_events_do_not_bring_the_old_name_back(self) -> None:
        prod = _production()
        rename.rename_in_production(prod, "shot", "001", "0010", "0015")
        prod["archived"][-1]["at"] = "2026-09-27 14:00"
        events = [{"file": "proj_sq001_sh0010_anim_blocking_main_v001.usd", "date": "2026-09-27", "time": "13:00"}]
        prod, _, _ = reconcile(prod, events)
        self.assertEqual(sorted(s["name"] for s in prod["shots"]), ["0015", "0020"])

    def test_a_stale_save_under_the_old_name_is_corrected(self) -> None:
        from features.production.api import keep_archived_out

        saved = _production()
        rename.rename_in_production(saved, "shot", "001", "0010", "0015")
        stale = _production()                       # another window, still 0010
        keep_archived_out(stale, saved)
        self.assertEqual(sorted(s["name"] for s in stale["shots"]), ["0015", "0020"])

    def test_quick_successive_renames_keep_the_stored_name(self) -> None:
        # 2026-10-01: 010 -> 015 -> 100 -> 015 in the same minute, the page's late
        # saves still carry intermediate names: the stored name always wins.
        from features.production.api import keep_archived_out

        saved = _production()
        for old, new in (("0010", "0015"), ("0015", "0100"), ("0100", "0015")):
            rename.rename_in_production(saved, "shot", "001", old, new)
        for stale_name in ("0010", "0015", "0100"):
            stale = _production()
            stale["shots"][0]["name"] = stale_name
            keep_archived_out(stale, saved)
            self.assertEqual(sorted(s["name"] for s in stale["shots"]), ["0015", "0020"], stale_name)

    def test_bad_or_taken_names_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            rename.rename_in_production(_production(), "shot", "001", "0010", "0020")
        with self.assertRaises(ValueError):
            rename.rename_in_production(_production(), "shot", "001", "0010", "plan1")


if __name__ == "__main__":
    unittest.main()
