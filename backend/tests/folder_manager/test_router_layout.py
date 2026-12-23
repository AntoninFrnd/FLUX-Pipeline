# ADR 0097: the folder_manager routes speak type/name/step/task/variant and build every
# path from flux_naming.layout (tokens.json holds value lists only). The route functions
# are called directly so the test does not need the whole app.

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import tokens_store as tok
from flux_naming import tokens as naming_tokens
from routers import folder_manager as fm


class RouterLayout(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.project = self.root / "proj"
        self.project.mkdir()
        tok.save_tokens(self.project, naming_tokens.build_default_tokens())
        p = mock.patch("routers.folder_manager.get_project_path", side_effect=lambda n: self.root / n)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)
        # Render scene generation runs hython in a thread: not here.
        r = mock.patch("features.folder_manager.api.create_sequence_render_scene_async")
        r.start()
        self.addCleanup(r.stop)

    def _run(self, coro):
        return asyncio.run(coro)

    def test_asset_create_then_list_and_suggest(self) -> None:
        res = self._run(fm.post_asset(fm.AssetCreate(project="proj", type="char", name="ogre")))
        self.assertEqual((res["type"], res["name"]), ("char", "ogre"))
        self.assertTrue((self.project / "assets" / "char" / "ogre").is_dir())
        self.assertEqual(self._run(fm.suggest_tokens("proj", "name", type="char"))["suggestions"], ["ogre"])
        (self.project / "assets" / "char" / "ogre" / "rig" / "rigging" / "main").mkdir(parents=True)
        self.assertEqual(self._run(fm.suggest_tokens("proj", "step", name="ogre"))["suggestions"], ["rig"])
        self.assertEqual(self._run(fm.suggest_tokens("proj", "task", name="ogre", step="rig"))["suggestions"],
                         ["rigging"])
        self.assertEqual(self._run(fm.suggest_tokens("proj", "variant", name="ogre", step="rig",
                                                     task="rigging"))["suggestions"], ["main"])

    def test_folders_with_an_invalid_name_are_not_suggested(self) -> None:
        self._run(fm.post_asset(fm.AssetCreate(project="proj", type="char", name="ogre")))
        ogre = self.project / "assets" / "char" / "ogre"
        for folder in ("My step/x", "rig/My task", "rig/v001", "rig/rigging/My variant", "rig/rigging/main"):
            (ogre / folder).mkdir(parents=True)
        for field, expected in (("step", ["rig"]), ("task", ["rigging"]), ("variant", ["main"])):
            found = self._run(fm.suggest_tokens("proj", field, name="ogre", step="rig", task="rigging"))
            self.assertEqual(found["suggestions"], expected)

    def test_sequence_and_shot_with_episode(self) -> None:
        seq = self._run(fm.post_sequence(fm.SequenceCreate(project="proj", seq_number=10, ep=1)))
        self.assertEqual(seq["seq"], "010")
        shot = self._run(fm.post_shot(fm.ShotCreate(project="proj", seq_number=10, shot_number=20, ep=1)))
        self.assertEqual((shot["seq"], shot["shot"]), ("010", "0020"))
        self.assertTrue((self.project / "shots" / "001" / "010" / "0020").is_dir())
        listed = self._run(fm.get_sequences("proj"))
        self.assertEqual(listed["sequences"], ["010"])
        self.assertEqual(listed["episodes"], {"010": "001"})
        self.assertEqual(set(listed["padding"]), {"ep", "seq", "shot"})
        self.assertEqual(self._run(fm.get_shots("proj", "010"))["shots"], ["010/0020"])

    def test_a_folder_made_by_hand_is_suggested_like_any_task(self) -> None:
        self._run(fm.post_asset(fm.AssetCreate(project="proj", type="char", name="ogre")))
        asked = {"project": "proj", "type": "char", "name": "ogre", "step": "sculpt", "task": "zbrush"}
        shown = self._run(fm.post_task_folder(fm.TaskFolderCreate(**asked, preview=True)))
        self.assertEqual((shown["rel_path"], shown["exists"]), ("assets/char/ogre/sculpt/zbrush", False))
        self.assertFalse((self.project / shown["rel_path"]).exists())

        self._run(fm.post_task_folder(fm.TaskFolderCreate(**asked)))
        self.assertTrue((self.project / shown["rel_path"]).is_dir())
        self.assertIn("sculpt", tok.load_tokens(self.project)["step"])
        self.assertEqual(self._run(fm.suggest_tokens("proj", "task", name="ogre", step="sculpt"))["suggestions"], ["zbrush"])
        with self.assertRaises(fm.HTTPException) as refused:
            self._run(fm.post_task_folder(fm.TaskFolderCreate(**asked)))
        self.assertEqual(refused.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
