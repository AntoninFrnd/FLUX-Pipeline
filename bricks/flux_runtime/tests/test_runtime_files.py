# force_remove / force_rmtree delete read-only trees (WinError 5); path_exists_safe survives a share that fails.

from __future__ import annotations

import contextlib
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_runtime import files


class ForceRemoveReadOnly(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._force_cleanup)

    def _force_cleanup(self):
        # Make sure nothing read-only is left behind for TemporaryDirectory.
        for p in self.root.rglob("*"):
            with contextlib.suppress(OSError):
                os.chmod(p, stat.S_IWRITE)
        self._tmp.cleanup()

    def test_force_rmtree_deletes_tree_with_readonly_file(self):
        d = self.root / "ARCHIVE" / "shot" / "SEQ001"
        d.mkdir(parents=True)
        f = d / "CHAR_REN_X_null_LIVE.exr"
        f.write_text("bytes")
        os.chmod(f, stat.S_IREAD)  # read-only → plain rmtree would WinError 5
        top = self.root / "ARCHIVE"
        files.force_rmtree(top)
        self.assertFalse(top.exists())

    def test_force_remove_single_readonly_file(self):
        f = self.root / "locked.txt"
        f.write_text("x")
        os.chmod(f, stat.S_IREAD)
        files.force_remove(f)
        self.assertFalse(f.exists())

    def test_force_rmtree_missing_path_is_noop(self):
        files.force_rmtree(self.root / "does_not_exist")  # must not raise

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to delete an open file")
    def test_a_held_file_is_named_in_the_error(self):
        held = self.root / "SHOT" / "held.ma"
        held.parent.mkdir()
        held.write_text("x")
        neighbour = held.with_name("a_neighbour.ma")
        neighbour.write_text("x")
        for target in (held.parent, held):
            with self.subTest(target=target.name), held.open(), self.assertRaises(OSError) as caught:
                files.force_remove(target)
            self.assertEqual(Path(caught.exception.filename), held)
            self.assertTrue(held.exists())
            self.assertTrue(neighbour.exists())

        files.force_rmtree(held.parent)
        self.assertFalse(held.parent.exists())

    def test_a_refused_rename_leaves_the_folder_intact(self):
        folder = self.root / "SHOT"
        folder.mkdir()
        (folder / "a.ma").write_text("x")
        refused = PermissionError(13, "held", str(folder))
        rename = os.rename

        def refuse_the_folder(source, target):
            if Path(source) == folder:
                raise refused
            rename(source, target)

        with (
            mock.patch("os.rename", side_effect=refuse_the_folder),
            mock.patch("time.sleep"),
            self.assertRaises(PermissionError) as caught,
        ):
            files.force_rmtree(folder)
        self.assertEqual(caught.exception.filename, str(folder))
        self.assertEqual([p.name for p in self.root.iterdir()], ["SHOT"])
        self.assertEqual((folder / "a.ma").read_text(), "x")

    def test_an_entry_gone_meanwhile_is_not_a_failure(self):
        folder = self.root / "SHOT"
        folder.mkdir()
        (folder / "a.ma").write_text("x")
        real_unlink = os.unlink

        def unlink_after_someone_else(path, **kwargs):
            real_unlink(path, **kwargs)
            raise PermissionError(13, "being deleted", str(path))

        with mock.patch("os.unlink", unlink_after_someone_else):
            files.force_rmtree(folder)
        self.assertFalse(folder.exists())

    def test_exists_is_false_when_the_share_fails(self):
        self.assertTrue(files.path_exists_safe(self.root))
        with mock.patch.object(Path, "exists", side_effect=OSError("share")):
            self.assertFalse(files.path_exists_safe(self.root))


class RefusedFiles(unittest.TestCase):
    """Windows refuses a file another program holds: a short hold is waited for, a long one is an error."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state.json"
        self.path.write_text("old", encoding="utf-8")
        waits = mock.patch("time.sleep")
        self.sleep = waits.start()
        self.addCleanup(waits.stop)

    def test_a_refused_replace_is_tried_again(self):
        real_replace = os.replace
        refusals = [PermissionError(5, "held"), PermissionError(5, "held")]

        def replace(source, target):
            if refusals:
                raise refusals.pop()
            real_replace(source, target)

        with mock.patch("os.replace", replace):
            files.replace_text(self.path, "new")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "new")

    def test_a_replace_always_refused_keeps_the_old_file_and_leaves_no_temp_file(self):
        with mock.patch("os.replace", side_effect=PermissionError(5, "held")), self.assertRaises(PermissionError):
            files.replace_text(self.path, "new")
        self.assertEqual(self.sleep.call_count, len(files.REFUSED_WAITS_S))
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["state.json"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "old")

    def test_a_refused_read_is_tried_again_and_a_missing_file_is_not(self):
        with mock.patch.object(Path, "read_text", side_effect=[PermissionError(13, "held"), "old"]):
            self.assertEqual(files.read_shared_text(self.path), "old")
        self.sleep.reset_mock()
        with self.assertRaises(FileNotFoundError):
            files.read_shared_text(self.path.with_name("absent.json"))
        self.sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
