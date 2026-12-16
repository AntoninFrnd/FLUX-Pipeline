"""PublishNotes: the note of a LAST, of a version folder or its files, and a folder's whole log."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_publisher.services.notes import PublishNotes, base_and_version

BASE = "proj_char_dingo_geo_modeling_main"
NOTES = (  # newest first
    {"name": BASE, "version": "v003", "modification": "fix uv", "user": "ADAM"},
    {"name": BASE, "version": "v002", "modification": "first pass", "user": "LOU"},
    {"name": BASE + "x", "version": "v009", "modification": "other asset", "user": "LOU"},
)


class NotesStore:
    def __init__(self, folder):
        self.folder = folder

    def read_notes(self, folder):
        return list(NOTES) if folder == self.folder else []


class PublishNotesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name)
        self.rel = "assets/char/dingo/geo/modeling/main"
        self.folder = self.project / self.rel
        (self.folder / "v002").mkdir(parents=True)
        (self.folder / "v002" / f"{BASE}_v002.usda").write_text("x")
        (self.folder / "last").mkdir()
        (self.folder / "last" / f"{BASE}_last.usda").write_text("x")
        self.notes = PublishNotes(NotesStore(self.folder))

    def test_last_shows_the_newest_note(self):
        note = self.notes.publish_notes(self.project, f"{self.rel}/last/{BASE}_last.usda")
        self.assertEqual((note["base"], note["version"]), (BASE, None))
        self.assertEqual(note["latest"]["modification"], "fix uv")
        self.assertEqual([n["version"] for n in note["history"]], ["v003", "v002"])

    def test_version_folder_and_its_file_show_that_version(self):
        for rel in ("v002", f"v002/{BASE}_v002.usda"):
            note = self.notes.publish_notes(self.project, f"{self.rel}/{rel}")
            self.assertEqual(note["latest"]["user"], "LOU", rel)

    def test_file_log_has_matched_and_whole_folder(self):
        log = self.notes.file_log(self.project, f"{self.rel}/last/{BASE}_last.usda")
        self.assertEqual((len(log["matched"]), len(log["folder_log"])), (2, 3))
        self.assertEqual(log["folder_path"], str(self.folder))

    def test_never_reads_above_the_project(self):
        note = PublishNotes(NotesStore(self.project.parent)).publish_notes(self.project, "x.ma")
        self.assertIsNone(note["latest"])

    def test_base_and_version_of_folders(self):
        self.assertEqual(base_and_version(self.folder / "v002"), (BASE, "v002"))
        self.assertEqual(base_and_version(self.folder), ("", None))
