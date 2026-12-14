# Live 2026-09-27: a shot deleted in Production came back with its folder a few seconds
# later (reconcile re-created it from its old publishes, a stale save re-synced it).
# ADR 0097: everything of a sequence lives under shots/[ep/]seq (render scene, work/).

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from core.tokens_store import load_tokens, save_tokens
from flux_naming.tokens import build_default_tokens
from features.production import api as archive
from features.production.api import reconcile


def _production() -> dict:
    return {
        "version": 1,
        "sequences": [{"id": "seq_a", "name": "001"}, {"id": "seq_b", "name": "002"}],
        "shots": [{"id": "sh_1", "seq_id": "seq_a", "name": "0010", "steps": []},
                  {"id": "sh_2", "seq_id": "seq_a", "name": "0020", "steps": []},
                  {"id": "sh_3", "seq_id": "seq_b", "name": "0010", "steps": []}],
        "assets": [], "asset_groups": [],
    }


def _event(seq: str, shot: str, date: str, time: str) -> dict:
    return {"action": "publish", "file": f"proj_sq{seq}_sh{shot}_anim_blocking_main_v001.usd",
            "date": date, "time": time, "dest_folder": f"shots/{seq}/{shot}/anim/blocking/main"}


class DeleteSeqShot(unittest.TestCase):
    def setUp(self) -> None:
        self.project = Path(tempfile.mkdtemp(prefix="flux_delseq_"))
        tokens = build_default_tokens()
        tokens["seq"] = {"001": None, "002": None}
        tokens["shot"] = {"001/0010": {}, "001/0020": {}, "002/0010": {}}
        save_tokens(self.project, tokens)
        for rel in ("shots/001/0010/anim", "shots/001/0020/anim", "shots/001/work/houdini/light",
                    "shots/002/0010"):
            (self.project / rel).mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.project, ignore_errors=True)

    def test_a_shot_delete_archives_its_folder_and_entity(self) -> None:
        prod = _production()
        res = archive.delete_seq_shot(self.project, prod, "shot", "001", "0020")
        self.assertEqual(res["removed_ids"], ["sh_2"])
        self.assertEqual(res["tokens_dropped"], ["shot/001/0020"])
        self.assertFalse((self.project / "shots/001/0020").exists())
        for rel in ("shots/001/0010", "shots/001/work"):
            self.assertTrue((self.project / rel).exists(), rel)
        self.assertEqual([s["id"] for s in prod["shots"]], ["sh_1", "sh_3"])

    def test_a_sequence_delete_takes_its_shots_and_work(self) -> None:
        prod = _production()
        res = archive.delete_seq_shot(self.project, prod, "seq", "001")
        self.assertEqual(res["removed_ids"], ["seq_a", "sh_1", "sh_2"])
        self.assertFalse((self.project / "shots/001").exists())
        self.assertTrue((self.project / "shots/002/0010").exists())
        self.assertEqual([s["id"] for s in prod["sequences"]], ["seq_b"])
        self.assertEqual(sorted(load_tokens(self.project)["shot"]), ["002/0010"])

    def test_archives_are_named_by_day_and_artist(self) -> None:
        # 2026-09-28: ARCHIVE/<date>_<artist>/..., a second one the same day gets _2.
        from datetime import datetime

        day = datetime.now().strftime("%Y-%m-%d")
        first = archive.archive_folder(self.project, "shots/001/0010", user="Adam")
        (self.project / "shots/001/0010").mkdir(parents=True)
        second = archive.archive_folder(self.project, "shots/001/0010", user="Adam")
        self.assertEqual(first, f"ARCHIVE/{day}_ADAM/shots/001/0010")
        self.assertEqual(second, f"ARCHIVE/{day}_ADAM_2/shots/001/0010")
        self.assertEqual(archive.archive_label("", datetime(2026, 9, 28)), "2026-09-28_INCONNU")

    def test_old_publishes_do_not_bring_the_shot_back(self) -> None:
        prod = _production()
        archive.remove_entity(prod, "shot", "001", "0020", at="2026-09-27 14:00")
        events = [_event("001", "0020", "2026-09-27", "13:59")]
        prod, _, _ = reconcile(prod, events)
        self.assertNotIn("0020", [s["name"] for s in prod["shots"] if s["seq_id"] == "seq_a"])
        # A publish made after the delete re-creates it (the shot is used again).
        events.append(_event("001", "0020", "2026-09-27", "14:05"))
        prod, _, _ = reconcile(prod, events)
        self.assertIn("0020", [s["name"] for s in prod["shots"] if s["seq_id"] == "seq_a"])

    def test_a_stale_save_cannot_restore_a_deleted_shot(self) -> None:
        saved = _production()
        archive.remove_entity(saved, "seq", "001")
        stale = _production()          # another window still holds 001
        dropped = archive.keep_archived_out(stale, saved)
        self.assertEqual(dropped, 3)
        self.assertEqual([s["name"] for s in stale["sequences"]], ["002"])
        self.assertEqual(len(stale[archive.ARCHIVED_KEY]), 1)
        # A shot re-created by name gets a new id: kept.
        stale["shots"].append({"id": "sh_new", "seq_id": "seq_b", "name": "0020"})
        self.assertEqual(archive.keep_archived_out(stale, saved), 0)


if __name__ == "__main__":
    unittest.main()
