# test_destination_preview.py - the read-only publisher "Destination" card through the door, on a real layout.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.publisher import api as publisher
from core.publish_store.publish_layout import publish_into_layout, reserve_layered_version, reserve_version

BASE = "proj_char_hero_geo_modeling_main"


class DestinationPreviewTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name)
        self.dest = self.project / "assets" / "char" / "hero" / "geo" / "modeling" / "main"
        patcher = mock.patch("core.publish_store.resolve.resolve_publish_path", return_value=self.dest)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _publish(self, ext: str, text: str) -> None:
        src = self.project / f"src{ext}"
        src.write_text(text)
        publish_into_layout(src, self.dest, BASE)

    def test_first_publish(self):
        info = publisher.destination_preview(self.project, BASE, ".mb")
        self.assertEqual(info["version"], "v001")
        self.assertTrue(info["first"])
        self.assertFalse(info["live_exists"])
        self.assertEqual(info["rel_path"], "assets/char/hero/geo/modeling/main")

    def test_existing_folder(self):
        self._publish(".mb", "1")
        self._publish(".mb", "2")
        self._publish(".abc", "a")
        info = publisher.destination_preview(self.project, BASE, "mb")
        self.assertEqual(info["version"], "v003")
        self.assertFalse(info["first"])
        self.assertTrue(info["live_exists"])
        # Previous version of this format first, then the other format's LIVE.
        self.assertEqual(info["existing"][:2], [f"v002/{BASE}_v002.mb", f"live/{BASE}_live.abc"])
        self.assertEqual(info["existing_versions"][f"live/{BASE}_live.abc"], "v001")
        shown = set(info["existing"]) | set(info["others"])
        self.assertIn(f"v001/{BASE}_v001.mb", shown)
        self.assertNotIn(f"live/{BASE}_live.mb", shown)   # rewritten by this publish

    def test_layered_usd_announces_the_version_it_writes(self):
        self._publish(".abc", "a")
        self._publish(".abc", "b")
        announced = publisher.destination_preview(self.project, BASE, ".usd", layered=True)["version"]
        self.assertEqual(announced, f"v{reserve_layered_version(self.dest, BASE):03d}")
        self.assertEqual(announced, "v003")

    def test_rendered_file_skips_the_folders_a_writer_skips(self):
        self._publish(".exr", "1")
        (self.dest / "v002").mkdir()
        announced = publisher.destination_preview(self.project, BASE, ".exr", rendered=True)["version"]
        self.assertEqual(announced, f"v{reserve_version(self.dest, BASE, '.exr'):03d}")
        self.assertEqual(announced, "v003")

    def test_unresolved(self):
        with mock.patch("core.publish_store.resolve.resolve_publish_path", return_value=None):
            self.assertIsNone(publisher.destination_preview(self.project, BASE, ".mb"))


if __name__ == "__main__":
    unittest.main()
