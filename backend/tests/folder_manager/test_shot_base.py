# A shot has the same folders whether it was made in the Folder Manager or in Production
# (ADR 0103): the shot, empty. A declared step or task stays in production.json.

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.folder_manager import api as ssc
from core.tokens_store import save_tokens
from flux_naming.tokens import build_default_tokens
from features.production.api import sync_production_to_disk

_NO_HIP = {"ok": False, "error": "test"}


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

    def test_folder_manager_and_production_give_the_same_folders(self) -> None:
        fm = ssc.create_shot(self.project, 1, 10)
        steps = [{"name": "anim", "step_tokens": ["anim"], "known_tasks": ["blocking"]}]
        production = {"sequences": [{"id": "s1", "name": "001"}],
                      "shots": [{"seq_id": "s1", "name": "0020", "steps": steps}]}
        sync_production_to_disk(self.project, production)
        self.assertEqual(_subdirs(fm), set())
        self.assertEqual(_subdirs(self.project / "shots" / "001" / "0020"), set())

    def test_an_existing_shot_keeps_what_it_has(self) -> None:
        note = self.project / "shots" / "001" / "0010" / "anim" / "blocking" / "keep.txt"
        note.parent.mkdir(parents=True)
        note.write_text("keep", encoding="utf-8")
        ssc.update_sequence(self.project, 1, [{"number": 10}])
        self.assertEqual(note.read_text(encoding="utf-8"), "keep")

    def test_a_project_on_the_old_shot_tree_gets_no_second_one(self) -> None:
        (self.project / "shot" / "sq010").mkdir(parents=True)
        production = {"sequences": [{"id": "s1", "name": "010"}], "shots": [{"seq_id": "s1", "name": "0020"}]}
        self.assertFalse(any(sync_production_to_disk(self.project, production).values()))
        self.assertFalse((self.project / "shots").exists())


if __name__ == "__main__":
    unittest.main()
