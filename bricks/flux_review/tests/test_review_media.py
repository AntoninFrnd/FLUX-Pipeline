"""Media rules and files of the review player: playable items, sibling videos, Keyframe install folders."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_review.infrastructure.install_scan import find_installed
from flux_review.infrastructure.media_files import folder_videos, sibling_videos, split_items


class MediaFilesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "anim" / "ref"
        self.folder.mkdir(parents=True)
        for name in ("v001.mp4", "v002.mp4", "LAST.mp4", "notes.txt"):
            (self.folder / name).write_bytes(b"x")

    def test_folder_videos_skip_last_copy(self):
        self.assertEqual([f.name for f in folder_videos(self.folder)], ["v001.mp4", "v002.mp4"])

    def test_last_kept_without_versions(self):
        other = Path(self._tmp.name) / "other"
        other.mkdir()
        (other / "last.mov").write_bytes(b"x")
        self.assertEqual([f.name for f in folder_videos(other)], ["last.mov"])

    def test_split_reports_missing_and_unsupported(self):
        ok, skipped = split_items(
            [
                {"path": str(self.folder / "v002.mp4")},
                {"path": str(self.folder / "notes.txt")},
                {"path": str(self.folder / "v009.mp4")},
                {"path": ""},
            ]
        )
        self.assertEqual(len(ok), 1)
        self.assertEqual([s["reason"][:6] for s in skipped], ["format", "introu", "introu"])

    def test_siblings_leave_out_asked_videos(self):
        siblings = sibling_videos([{"path": str(self.folder / "v002.mp4")}])
        self.assertEqual([f.name for f in siblings], ["v001.mp4"])


class InstallScanTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        # Every root points inside the temp folder, so the real Program Files is never searched.
        self.environment = {
            "ProgramFiles": str(root / "pf"),
            "ProgramFiles(x86)": str(root / "pf86"),
            "LOCALAPPDATA": str(root / "local"),
        }
        for name in ("pf", "pf86", "local"):
            (root / name).mkdir()
        self.root = root

    def test_nothing_installed(self):
        self.assertIsNone(find_installed(self.environment))

    def test_newest_folder_and_pro_first(self):
        for folder, exe in (("Keyframe MP 2", "KeyframeMP.exe"), ("Keyframe Pro 3", "KeyframePro.exe")):
            (self.root / "pf" / folder / "bin").mkdir(parents=True)
            (self.root / "pf" / folder / "bin" / exe).write_bytes(b"")
        found = find_installed(self.environment)
        self.assertEqual(found, self.root / "pf" / "Keyframe Pro 3" / "bin" / "KeyframePro.exe")


if __name__ == "__main__":
    unittest.main()
