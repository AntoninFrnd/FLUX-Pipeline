# N7: the note of a published file (who, when, what) read from modif_logs.json, through the door.
# The name rules (which base and version a published name is) are tested in bricks/flux_publisher.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.publisher import api as publisher

_LOGS = [  # newest first, as read_logs returns them
    {"name": "proj_char_dingo_geo_modeling_main", "date": "2026-09-19", "time": "10:00", "version": "v003",
     "modification": "fix uv", "user": "ADAM"},
    {"name": "proj_char_dingo_geo_modeling_main", "date": "2026-09-18", "time": "09:00", "version": "v002",
     "modification": "first pass", "user": "LOU"},
    {"name": "proj_char_dingo_geo_modeling_mainx", "date": "2026-09-18", "time": "09:00", "version": "v009",
     "modification": "other asset", "user": "LOU"},
]


class PublishNote(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name)
        self.folder = self.project / "assets/char/dingo/geo/modeling/main"
        (self.folder / "v002").mkdir(parents=True)
        (self.folder / "v002" / "proj_char_dingo_geo_modeling_main_v002.usda").write_text("x")
        (self.folder / "last").mkdir()
        (self.folder / "last" / "proj_char_dingo_geo_modeling_main_last.usda").write_text("x")
        patcher = mock.patch("core.publish_store.modif_log.read_logs",
                                    side_effect=lambda f: _LOGS if Path(f) == self.folder else [])
        patcher.start()
        self.addCleanup(patcher.stop)

    def _note(self, rel: str) -> dict:
        return publisher.publish_notes(self.project, "assets/char/dingo/geo/modeling/main/" + rel)

    def _log(self, rel: str) -> dict:
        return publisher.file_log(self.project, "assets/char/dingo/geo/modeling/main/" + rel)

    def test_file_log_returns_matched_and_folder(self) -> None:
        r = self._log("last/proj_char_dingo_geo_modeling_main_last.usda")
        # matched: entries whose name matches the file's base.
        self.assertEqual(len(r["matched"]), 2)
        # folder_log: everything in this folder's modif_logs.json (all 3 entries).
        self.assertEqual(len(r["folder_log"]), 3)
        self.assertEqual(r["folder_path"], str(self.folder))
        self.assertEqual(r["base"], "proj_char_dingo_geo_modeling_main")

    def test_last_shows_the_newest_note(self) -> None:
        note = self._note("last/proj_char_dingo_geo_modeling_main_last.usda")
        self.assertEqual((note["base"], note["version"]), ("proj_char_dingo_geo_modeling_main", None))
        self.assertEqual(note["latest"]["modification"], "fix uv")
        self.assertEqual([e["version"] for e in note["history"]], ["v003", "v002"])

    def test_a_version_folder_or_its_files_show_that_version(self) -> None:
        for rel in ("v002", "v002/proj_char_dingo_geo_modeling_main_v002.usda"):
            note = self._note(rel)
            self.assertEqual(note["version"], "v002", rel)
            self.assertEqual(note["latest"]["user"], "LOU", rel)

    def test_no_log_no_note(self) -> None:
        note = publisher.publish_notes(self.project, "assets/char/dingo/rig/rigging/main/last/proj_char_dingo_rig_rigging_main_last.usda")
        self.assertIsNone(note["latest"])
        self.assertEqual(note["history"], [])


if __name__ == "__main__":
    unittest.main()
