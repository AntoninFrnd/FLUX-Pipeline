# Bug A5 (2026-10-09): a shot task made in Production was created on disk but the sync
# log did not count it. ADR 0097: shot step rows map to shots/[ep/]seq/shot/{step}/{task}.

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.folder_manager import seq_shot_creator as ssc
from core.tokens_store import save_tokens
from flux_naming.tokens import build_default_tokens
from features.production.api import ref_media as production_ref_media
from features.production.api import row_steps, sync_production_to_disk


def _production(rows: list[dict]) -> dict:
    return {"sequences": [{"id": "s1", "name": "010"}, {"id": "s2", "name": "020"}],
            "shots": [{"seq_id": "s1", "name": "0030", "steps": rows}]}


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.project = Path(tempfile.mkdtemp(prefix="flux_a5_")) / "proj"
        self.project.mkdir()
        self.addCleanup(shutil.rmtree, self.project.parent, True)
        self.tokens = build_default_tokens()
        save_tokens(self.project, self.tokens)
        for name in ("create_sequence_render_scene_async", "_write_shot_stage"):
            patcher = mock.patch.object(ssc, name, return_value=None)
            patcher.start()
            self.addCleanup(patcher.stop)


class SyncCountsWhatItCreates(_Base):
    def test_task_counted_and_noop_counts_nothing(self) -> None:
        anim = {"name": "anim", "step_tokens": ["anim"], "known_tasks": []}
        first = sync_production_to_disk(self.project, _production([anim]))
        self.assertEqual(first["sequences"], 2)
        self.assertEqual(first["shots"], 1)
        self.assertEqual(first["tasks"], 0)

        anim["known_tasks"] = ["muscles"]
        second = sync_production_to_disk(self.project, _production([anim]))
        self.assertTrue((self.project / "shots/010/0030/anim/muscles").is_dir())
        self.assertEqual(second, {"assets": 0, "sequences": 0, "shots": 0, "steps": 0, "tasks": 1})

        third = sync_production_to_disk(self.project, _production([anim]))
        self.assertFalse(any(third.values()), third)

    def test_unknown_shot_step_makes_no_folder(self) -> None:
        roto = {"name": "roto", "step_tokens": ["roto"], "known_tasks": ["mask"]}
        sync_production_to_disk(self.project, _production([roto]))
        self.assertFalse((self.project / "shots/010/0030/roto").exists())


class RowSteps(unittest.TestCase):
    def test_step_tokens_win_over_the_name(self) -> None:
        self.assertEqual(row_steps({"name": "lighting", "step_tokens": ["light"]}), ["light"])
        self.assertEqual(row_steps({"name": "roto", "step_tokens": []}), ["roto"])
        self.assertEqual(row_steps({"name": "", "step_tokens": []}), [])


class RefMediaShotRoot(_Base):
    def test_shot_step_task_root(self) -> None:
        rel = production_ref_media().resolve_ref_root(self.project, "shot", seq="010", shot="0030", step="light", task="key")
        self.assertEqual(rel, "shots/010/0030/light/key")

    def test_sequence_step_root(self) -> None:
        rel = production_ref_media().resolve_ref_root(self.project, "seq", seq="010", step="light")
        self.assertEqual(rel, "shots/010/light")

    def test_episode_comes_from_the_seq_token(self) -> None:
        self.tokens["ep"] = ["001"]
        self.tokens["seq"]["010"] = "001"
        save_tokens(self.project, self.tokens)
        rel = production_ref_media().resolve_ref_root(self.project, "shot", seq="010", shot="0030", step="anim")
        self.assertEqual(rel, "shots/001/010/0030/anim")


if __name__ == "__main__":
    unittest.main()
