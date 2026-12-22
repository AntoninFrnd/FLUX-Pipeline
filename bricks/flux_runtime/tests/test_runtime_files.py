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
        f = d / "CHAR_REN_X_null_LAST.exr"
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
        for target in (held.parent, held):
            with self.subTest(target=target.name), held.open(), self.assertRaises(OSError) as caught:
                files.force_remove(target)
            self.assertEqual(Path(caught.exception.filename), held)
            self.assertTrue(held.exists())

        files.force_rmtree(held.parent)
        self.assertFalse(held.parent.exists())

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


if __name__ == "__main__":
    unittest.main()
