# file_operations: a copy or a move never overwrites by itself, and landing on a folder keeps the name.

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from flux_runtime import file_operations


class FileOperations(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "a.txt"
        self.source.write_text("new", encoding="utf-8")
        self.shelf = file_operations.make_dir(self.root / "shelf")

    def test_copy_onto_a_folder_then_refuses_to_overwrite(self):
        landed = file_operations.copy_path(self.source, self.shelf)
        self.assertEqual(landed, self.shelf / "a.txt")

        landed.write_text("old", encoding="utf-8")
        with self.assertRaises(ValueError):
            file_operations.copy_path(self.source, self.shelf)
        file_operations.copy_path(self.source, self.shelf, overwrite=True)
        self.assertEqual(landed.read_text(encoding="utf-8"), "new")

    def test_move_onto_a_folder_never_overwrites(self):
        (self.shelf / "a.txt").write_text("old", encoding="utf-8")
        with self.assertRaises(ValueError):
            file_operations.move_path(self.source, self.shelf)
        self.assertTrue(self.source.exists())

    @unittest.skipUnless(sys.platform == "win32", "only Windows refuses to move a file in use")
    def test_a_folder_with_an_open_file_does_not_move_at_all(self):
        shot = file_operations.make_dir(self.root / "shot")
        for name in ("a.ma", "held.ma"):
            (shot / name).write_text("x", encoding="utf-8")

        with (shot / "held.ma").open(), self.assertRaisesRegex(PermissionError, "held.ma est ouvert"):
            file_operations.move_path(shot, self.shelf)
        self.assertEqual(sorted(path.name for path in shot.iterdir()), ["a.ma", "held.ma"])
        self.assertFalse((self.shelf / "shot").exists())

        file_operations.move_path(shot, self.shelf)
        self.assertTrue((self.shelf / "shot" / "held.ma").exists())

    def test_list_by_kind_and_name(self):
        def listed(**options):
            return [Path(path).name for path in file_operations.list_paths(self.root, **options)]

        self.assertEqual(listed(), ["a.txt"])
        self.assertEqual(listed(kind="dir"), ["shelf"])
        self.assertEqual(listed(kind="both"), ["a.txt", "shelf"])
        self.assertEqual(listed(kind="both", match=lambda name: name.startswith("s")), ["shelf"])


if __name__ == "__main__":
    unittest.main()
