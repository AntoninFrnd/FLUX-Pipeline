"""Disk page from the pipeline index: scan reads the index only, refresh walks and rewrites it (ADR 0093)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_system.infrastructure.index_files import PipelineIndexes
from flux_system.services.disk_usage import DiskUsage

SETUP_DIR = "_flux_setup"


def _write(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * size)


class DiskUsageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.projects = Path(tmp.name)
        _write(self.projects / "PROJ_A" / "a.abc", 2000)
        _write(self.projects / "PROJ_A" / "b.usda", 500)
        _write(self.projects / "PROJ_B" / "big.exr", 10000)
        _write(self.projects / "PROJ_B" / "small.txt", 100)
        self.indexes = PipelineIndexes(SETUP_DIR)
        self.disk = DiskUsage(projects_dir=lambda: self.projects, indexes=self.indexes)
        self.disk.refresh(author="adam")

    def test_scan_sorts_heaviest_first(self):
        view = self.disk.scan(limit=10)
        self.assertEqual(view["file_count"], 4)
        self.assertEqual(view["total_bytes"], 12600)
        sizes = [row["size"] for row in view["top_files"]]
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        self.assertEqual(view["top_files"][0]["rel"], "PROJ_B/big.exr")
        self.assertEqual(view["top_files"][0]["project"], "PROJ_B")

    def test_limit_cuts_the_list_not_the_totals(self):
        view = self.disk.scan(limit=2)
        self.assertEqual(len(view["top_files"]), 2)
        self.assertEqual(view["file_count"], 4)

    def test_by_project_heaviest_first(self):
        view = self.disk.scan(limit=10)
        by_project = {row["project"]: row for row in view["by_project"]}
        self.assertEqual(by_project["PROJ_A"]["size"], 2500)
        self.assertEqual(by_project["PROJ_A"]["file_count"], 2)
        self.assertEqual(by_project["PROJ_B"]["size"], 10100)
        self.assertEqual(view["by_project"][0]["project"], "PROJ_B")

    def test_one_project_scope(self):
        view = self.disk.scan(project="PROJ_A", limit=10)
        self.assertEqual(view["file_count"], 2)
        self.assertEqual(view["by_project"], [])
        self.assertTrue(all(row["rel"].startswith("PROJ_A/") for row in view["top_files"]))

    def test_a_project_that_is_not_shown_is_neither_read_nor_walked(self):
        disk = DiskUsage(lambda: self.projects, self.indexes, is_shown=lambda name: name == "PROJ_A")
        for view in (disk.scan(), disk.refresh(author="bob")):
            self.assertEqual({row["project"] for row in view["top_files"]}, {"PROJ_A"})
        self.assertEqual(disk.scan(project="PROJ_B")["file_count"], 0)

    def test_scan_never_walks(self):
        _write(self.projects / "PROJ_A" / "new.exr", 99999)
        with mock.patch("os.walk", side_effect=AssertionError("walked")):
            view = self.disk.scan(limit=10)
        self.assertEqual(view["file_count"], 4)
        self.assertEqual(view["scanned_by"], "adam")
        self.assertIsNotNone(view["scanned_at"])
        self.assertEqual(view["not_indexed"], [])

    def test_refresh_rewrites_the_index(self):
        _write(self.projects / "PROJ_A" / "new.exr", 99999)
        self.assertEqual(self.disk.refresh(author="bob")["file_count"], 5)
        view = self.disk.scan(limit=10)
        self.assertEqual(view["top_files"][0]["rel"], "PROJ_A/new.exr")
        self.assertEqual(view["scanned_by"], "bob")

    def test_missing_or_corrupt_index_reads_as_not_indexed(self):
        self.indexes.index_path(self.projects / "PROJ_A").unlink()
        broken = self.indexes.index_path(self.projects / "PROJ_B")
        for text in (
            "{not json",
            "[]",
            '{"version": 1}',
            '{"version":1,"scanned_at":1,"scanned_by":"a","dirs":[],"files":[["x"]]}',
            '{"version":2,"scanned_at":1,"scanned_by":"a","dirs":[],"files":[]}',
        ):
            broken.write_text(text, encoding="utf-8")
            view = self.disk.scan(limit=10)
            self.assertEqual(view["file_count"], 0, text)
            self.assertEqual(view["not_indexed"], ["PROJ_A", "PROJ_B"], text)
            self.assertIsNone(view["scanned_at"])

    def test_failed_write_keeps_the_previous_index(self):
        target = self.indexes.index_path(self.projects / "PROJ_A")
        before = target.read_bytes()
        with mock.patch("os.replace", side_effect=PermissionError("locked")):
            view = self.disk.refresh(project="PROJ_A", author="bob")
        self.assertEqual(len(view["errors"]), 1)
        self.assertEqual(view["file_count"], 2)
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual([path.name for path in target.parent.iterdir()], [target.name])

    def test_index_does_not_count_itself(self):
        self.assertEqual(self.disk.refresh(author="adam")["file_count"], 4)

    def test_a_name_with_a_path_is_refused(self):
        for name in ("..", "PROJ_A/..", "../PROJ_A", "."):
            self.assertEqual(self.disk.refresh(project=name, author="adam")["file_count"], 0, name)
        self.assertFalse((self.projects.parent / SETUP_DIR / "pipeline_index.json").exists())

    def test_missing_project_is_empty(self):
        view = self.disk.scan(project="PROJ_MISSING", limit=10)
        self.assertEqual((view["file_count"], view["total_bytes"], view["top_files"]), (0, 0, []))

    def test_index_round_trip_keeps_folders(self):
        index = self.indexes.load(self.projects / "PROJ_A")
        self.assertIsNotNone(index)
        built = self.indexes.build(self.projects / "PROJ_A", "adam")
        self.assertIn(SETUP_DIR, built["dirs"])
        self.assertEqual(sorted(row[0] for row in built["files"]), ["a.abc", "b.usda"])


if __name__ == "__main__":
    unittest.main()
