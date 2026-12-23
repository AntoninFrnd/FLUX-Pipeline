"""Folders made by hand: the path shown is the path created, a free step joins the project, no reserved name."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_folders import Assets, Sequences, TaskFolderRequest, TaskFolders, ensure_artist_folders
from test_folders_tree import _Tokens


class ByHand(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.tokens = _Tokens()
        self.folders = TaskFolders(self.tokens)
        Assets(self.tokens).create(self.root, "char", "utah")
        Sequences(self.tokens, lambda p, seq: None).create_shot(self.root, 10, 20, ep=1)

    def shot(self, **names):
        return TaskFolderRequest(seq="010", shot="0020", **names)

    def test_the_path_is_shown_then_created_and_the_free_step_is_known(self):
        request = self.shot(step="FX fire", task="Big Flames")
        shown = self.folders.find(self.root, request)
        self.assertEqual(shown.path.relative_to(self.root).as_posix(), "shots/001/010/0020/fxFire/bigFlames")
        self.assertFalse(shown.path.exists())

        created = self.folders.create(self.root, request)
        self.assertEqual(created.path, shown.path)
        self.assertTrue(created.path.is_dir())
        self.assertIn("fxFire", self.tokens.load(self.root)["step_shot"])
        with self.assertRaises(FileExistsError):
            self.folders.create(self.root, request)

    def test_another_spelling_of_a_folder_is_the_same_folder(self):
        self.folders.create(self.root, self.shot(step="fxFire", task="flames"))
        found = self.folders.find(self.root, self.shot(step="fxfire", task="Flames"))
        self.assertEqual((found.step, found.exists), ("fxFire", True))

    def test_variant_and_work_folder_of_an_asset(self):
        utah = {"type": "char", "name": "utah", "step": "rig"}
        variant = self.folders.create(self.root, TaskFolderRequest(**utah, task="rigging", variant="old"))
        work = self.folders.create(self.root, TaskFolderRequest(**utah, software="maya"))
        self.assertEqual(variant.path.relative_to(self.root).as_posix(), "assets/char/utah/rig/rigging/old")
        self.assertEqual(work.path.relative_to(self.root).as_posix(), "assets/char/utah/work/maya/rig")

    def test_reserved_and_empty_names_are_refused(self):
        for names in (
            {"step": "work", "task": "a"},
            {"step": "USD", "task": "a"},
            {"step": "fx", "task": "ref"},
            {"step": "fx", "task": "v001"},
            {"step": "fx", "task": "w12"},
            {"step": "fx", "task": ""},
            {"step": "../..", "task": "a"},
            {"step": "fx", "software": "nuke"},
        ):
            with self.subTest(names), self.assertRaises(ValueError):
                self.folders.find(self.root, self.shot(**names))

    def test_an_unknown_entity_is_refused(self):
        with self.assertRaises(ValueError):
            self.folders.find(self.root, TaskFolderRequest(type="char", name="nobody", step="rig", task="rigging"))
        with self.assertRaises(ValueError):
            self.folders.find(self.root, TaskFolderRequest(type="..", name="utah", step="rig", task="rigging"))

    def test_artist_folders_keep_what_is_inside(self):
        ensure_artist_folders(self.root, ["LEA", "TOM"])
        note = self.root / "user" / "LEA" / "note.txt"
        note.write_text("mine", encoding="utf-8")
        ensure_artist_folders(self.root, ["LEA"])
        self.assertEqual(note.read_text(encoding="utf-8"), "mine")
        self.assertTrue((self.root / "user" / "TOM").is_dir())


if __name__ == "__main__":
    unittest.main()
