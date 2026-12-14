"""Feeds: hot logs stay bounded without losing an entry, archives read newest first, read state."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from flux_activity.core.history import HistoryLimits
from flux_activity.infrastructure.file_store import FileStore
from flux_activity.infrastructure.folder_files import FolderFiles
from flux_activity.services.feeds import Feeds
from flux_runtime.json_files import read_jsonl

SMALL = HistoryLimits(max_events=10, max_days=3650, slack=5)


def event(index: int, month: str = "09") -> dict:
    """An event whose sort key grows with its index."""
    return {"id": f"e{index:04d}", "date": f"2026-{month}-01", "time": f"{index // 60:02d}:{index % 60:02d}"}


class FeedsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.files = FolderFiles(self.root)
        self.log = self.files.activity_log()

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def feeds(self, limits: HistoryLimits = SMALL) -> Feeds:
        return Feeds(FileStore(), self.files, limits)

    def append_each(self, count: int) -> None:
        feeds = self.feeds()
        for index in range(count):
            self.assertTrue(feeds.append("activity_log", self.log, [event(index)], "activite"))

    def test_hot_log_stays_bounded_and_loses_nothing(self) -> None:
        self.append_each(50)

        hot_ids = {entry["id"] for entry in read_jsonl(self.log)}
        archived, _ = self.feeds().read_archive("activite", limit=1000)
        archived_ids = {entry["id"] for entry in archived}

        self.assertLessEqual(len(hot_ids), 15)
        self.assertIn("e0049", hot_ids)
        self.assertEqual(hot_ids | archived_ids, {f"e{index:04d}" for index in range(50)})
        self.assertEqual(hot_ids & archived_ids, set())

    def test_no_rotation_below_the_threshold(self) -> None:
        self.append_each(12)
        self.assertFalse(self.files.archive_dir().exists())

    def test_old_entries_leave_the_hot_log(self) -> None:
        stale = [{"id": f"old{index}", "date": "2020-01-01", "time": "00:00"} for index in range(2)]
        recent = [event(index) for index in range(20)]
        feeds = self.feeds(HistoryLimits(max_events=10, max_days=30, slack=5))
        feeds.append("activity_log", self.log, stale + recent, "activite")

        hot_ids = {entry["id"] for entry in read_jsonl(self.log)}
        archived, _ = feeds.read_archive("activite", limit=1000)
        self.assertEqual(hot_ids & {"old0", "old1"}, set())
        self.assertLessEqual({"old0", "old1"}, {entry["id"] for entry in archived})

    def test_archive_pages_newest_first(self) -> None:
        self.append_each(50)
        first, more = self.feeds().read_archive("activite", limit=5, offset=0)
        second, _ = self.feeds().read_archive("activite", limit=5, offset=5)

        self.assertTrue(more)
        self.assertGreater(first[0]["id"], first[-1]["id"])
        self.assertEqual({entry["id"] for entry in first} & {entry["id"] for entry in second}, set())

    def test_no_archive_folder_reads_nothing(self) -> None:
        self.assertEqual(self.feeds().read_archive("activite"), ([], False))

    def test_read_ids_roundtrip_pruned_to_live_ids(self) -> None:
        feeds = self.feeds()
        self.assertEqual(feeds.read_ids(self.log), set())

        self.assertTrue(feeds.mark_read(self.log, {"e1", "e2", "stale"}, live_ids={"e1", "e2", "e3"}))
        self.assertEqual(feeds.read_ids(self.log), {"e1", "e2"})
        self.assertTrue((self.log.parent / "activite_read.json").is_file())


if __name__ == "__main__":
    unittest.main()
