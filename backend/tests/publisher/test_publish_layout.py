# test_publish_layout.py - one variant folder per base (ADR 0097): immutable vNNN/ folders,
# one LIVE per extension in live/.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.publish_store.publish_layout import (
    find_live_file, find_version_file, highest_flat_version,
    highest_version_any, live_extensions, publish_into_layout,
    reserve_version, sequence_folder,
)

_BASE = "proj_char_cecile_rig_rigging_main"


def _src(dir_: Path, name: str, text: str = "x") -> Path:
    p = dir_ / name
    p.write_text(text)
    return p


class PublishLayout(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.dest = self.tmp / "main"

    def test_first_publish_writes_version_then_live(self):
        path, ver = publish_into_layout(_src(self.tmp, "export.abc", "v1"), self.dest, _BASE)
        self.assertEqual(ver, 1)
        self.assertEqual((self.dest / "v001" / f"{_BASE}_v001.abc").read_text(), "v1")
        self.assertEqual(path, self.dest / "live" / f"{_BASE}_live.abc")
        self.assertEqual(path.read_text(), "v1")
        self.assertTrue((self.dest / "live" / f"{_BASE}_live.abc.flux.json").is_file())
        self.assertEqual(highest_flat_version(self.dest, _BASE), 1)

    def test_second_publish_never_rewrites_versions(self):
        _p1, v1 = publish_into_layout(_src(self.tmp, "a.abc", "v1"), self.dest, _BASE)
        p2, v2 = publish_into_layout(_src(self.tmp, "b.abc", "v2"), self.dest, _BASE)
        self.assertEqual((v1, v2), (1, 2))
        self.assertEqual((self.dest / "v001" / f"{_BASE}_v001.abc").read_text(), "v1")
        self.assertEqual((self.dest / "v002" / f"{_BASE}_v002.abc").read_text(), "v2")
        self.assertEqual(p2.read_text(), "v2")
        self.assertFalse((self.dest / "v003").exists())

    def test_live_path_is_stable_across_publishes(self):
        p1, _ = publish_into_layout(_src(self.tmp, "a.abc", "1"), self.dest, _BASE)
        p2, _ = publish_into_layout(_src(self.tmp, "b.abc", "2"), self.dest, _BASE)
        self.assertEqual(p1, p2)
        self.assertEqual(p2.read_text(), "2")

    def test_formats_share_version_folders_with_own_lineage(self):
        publish_into_layout(_src(self.tmp, "a.abc", "a1"), self.dest, _BASE)
        _, av2 = publish_into_layout(_src(self.tmp, "b.abc", "a2"), self.dest, _BASE)
        _, fv1 = publish_into_layout(_src(self.tmp, "c.fbx", "f1"), self.dest, _BASE)
        self.assertEqual((av2, fv1), (2, 1))
        self.assertTrue((self.dest / "v001" / f"{_BASE}_v001.fbx").is_file())
        self.assertEqual(highest_flat_version(self.dest, _BASE, ".fbx"), 1)
        self.assertEqual(live_extensions(self.dest, _BASE), [".abc", ".fbx"])

    def test_reserve_version_creates_the_folder(self):
        publish_into_layout(_src(self.tmp, "a.abc", "1"), self.dest, _BASE)
        ver = reserve_version(self.dest, _BASE, ".abc")
        self.assertEqual(ver, 2)
        self.assertTrue(sequence_folder(self.dest, _BASE, ver).is_dir())


class LayoutReaders(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.dest = self.tmp / "main"

    def test_find_live_and_version_file(self):
        publish_into_layout(_src(self.tmp, "a.abc", "1"), self.dest, _BASE)
        publish_into_layout(_src(self.tmp, "b.abc", "2"), self.dest, _BASE)
        self.assertEqual(find_live_file(self.dest, _BASE, "abc").read_text(), "2")
        self.assertEqual(find_version_file(self.dest, _BASE, "v001").read_text(), "1")
        self.assertIsNone(find_version_file(self.dest, _BASE, "v999"))

    def test_highest_version_counts_all_formats(self):
        publish_into_layout(_src(self.tmp, "a.abc", "1"), self.dest, _BASE)
        publish_into_layout(_src(self.tmp, "b.abc", "2"), self.dest, _BASE)
        self.assertEqual(highest_version_any(self.dest, _BASE), 2)


if __name__ == "__main__":
    unittest.main()
