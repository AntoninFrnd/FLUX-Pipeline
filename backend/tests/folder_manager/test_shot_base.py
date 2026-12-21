# A shot has the same folders whether it was made in the Folder Manager or in Production
# (ADR 0097): the shot, one {step} folder per shot step, its stage. {task} folders only
# when declared.

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.folder_manager import api as ssc
from core.tokens_store import save_tokens
from flux_naming.constants import DEFAULT_SHOT_STEPS
from flux_naming.tokens import build_default_tokens
from features.production.api import sync_production_to_disk

_NO_HIP = {"ok": False, "error": "test"}
_STEPS = set(DEFAULT_SHOT_STEPS)


def _subdirs(folder: Path) -> set[str]:
    return {p.name for p in folder.iterdir() if p.is_dir()}


class ShotBase(unittest.TestCase):
    def setUp(self) -> None:
        self.project = Path(tempfile.mkdtemp(prefix="flux_shotbase_")) / "proj"
        self.project.mkdir()
        self.addCleanup(shutil.rmtree, self.project.parent, True)
        save_tokens(self.project, build_default_tokens())
        patcher = mock.patch.object(ssc, "create_sequence_render_scene_async", return_value=_NO_HIP)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_step_folders_inside_the_shot(self) -> None:
        dirs = ssc.shot_step_dirs(self.project, "010", "0010")
        self.assertEqual({d.name for d in dirs}, _STEPS)
        self.assertTrue(all(d.parent == self.project / "shots" / "010" / "0010" for d in dirs))

    def test_folder_manager_and_production_give_the_same_folders(self) -> None:
        with mock.patch.object(ssc, "_write_shot_stage") as write_stage:
            fm = ssc.create_shot(self.project, 1, 10)
        write_stage.assert_called_once_with(self.project, "001", "0010")
        production = {"sequences": [{"id": "s1", "name": "001"}],
                      "shots": [{"seq_id": "s1", "name": "0020", "tasks": []}]}
        sync_production_to_disk(self.project, production)
        prod = self.project / "shots" / "001" / "0020"
        self.assertEqual(_subdirs(fm), _STEPS)
        self.assertEqual(_subdirs(fm), _subdirs(prod))

    def test_task_folders_only_when_declared(self) -> None:
        ssc.update_sequence(self.project, 1, [{"number": 10, "steps": [
            {"step": "anim", "tasks": ["blocking"]}, {"step": "paint", "tasks": ["x"]}]}])
        shot = self.project / "shots" / "001" / "0010"
        self.assertEqual(_subdirs(shot / "anim"), {"blocking"})
        self.assertEqual(_subdirs(shot / "layout"), set())
        self.assertFalse((shot / "paint").exists())          # not a shot step of the project

    def test_an_existing_shot_gets_the_base_without_losing_anything(self) -> None:
        shot = self.project / "shots" / "001" / "0010"
        (shot / "anim" / "blocking").mkdir(parents=True)
        (shot / "anim" / "blocking" / "keep.txt").write_text("keep", encoding="utf-8")
        created = ssc.ensure_shot_base(self.project, "001", "0010")
        self.assertEqual({p.name for p in created}, _STEPS - {"anim"})
        self.assertEqual((shot / "anim" / "blocking" / "keep.txt").read_text(encoding="utf-8"), "keep")
        self.assertEqual(ssc.ensure_shot_base(self.project, "001", "0010"), [])


if __name__ == "__main__":
    unittest.main()
