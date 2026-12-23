"""DestinationPreview: next version and the most telling existing entries, over a fake layout store."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_publisher.services.destination import DestinationPreview

BASE = "proj_char_hero_geo_modeling_main"


class LayoutStore:
    """Reads the vNNN/ and last/ folders the test writes."""

    def __init__(self, folder):
        self.folder = folder

    def resolve_folder(self, project_path, filename):
        return self.folder

    def version_folders(self, folder):
        return sorted((int(d.name[1:]), d) for d in folder.glob("v[0-9][0-9][0-9]") if d.is_dir())

    def highest_file_version(self, folder, base, extension):
        found = [n for n, d in self.version_folders(folder) if (d / f"{base}_v{n:03d}{extension}").exists()]
        return max(found, default=0)

    def highest_sequence_version(self, folder, base, extension):
        return 0

    def is_listed(self, name):
        return not name.endswith(".flux.json")

    def last_extensions(self, folder, base):
        return sorted(
            p.name.split("_last", 1)[1] for p in (folder / "last").glob(f"{base}_last.*") if self.is_listed(p.name)
        )

    def last_version_label(self, folder, base, extension):
        return "v001"


class DestinationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name)
        self.folder = self.project / "assets" / "hero"
        self.preview = DestinationPreview(LayoutStore(self.folder))

    def _write(self, rel):
        path = self.folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")

    def test_first_publish(self):
        info = self.preview.destination_preview(self.project, BASE, "mb")
        self.assertEqual((info["version"], info["first"], info["rel_path"]), ("v001", True, "assets/hero"))

    def test_existing_folder(self):
        self._write(f"v001/{BASE}_v001.mb")
        self._write(f"v002/{BASE}_v002.abc")
        self._write(f"last/{BASE}_last.mb")
        self._write(f"last/{BASE}_last.abc")
        self._write(f"last/{BASE}_last.abc.flux.json")
        info = self.preview.destination_preview(self.project, BASE, ".mb")
        self.assertEqual(info["version"], "v002")
        self.assertTrue(info["last_exists"])
        self.assertEqual(info["existing"][:2], [f"v001/{BASE}_v001.mb", f"last/{BASE}_last.abc"])
        self.assertEqual(info["existing_versions"], {f"last/{BASE}_last.abc": "v001"})

    def test_layered_usd_takes_the_next_free_folder(self):
        self._write(f"v001/{BASE}.usd")
        self._write(f"v002/{BASE}_v002.abc")
        info = self.preview.destination_preview(self.project, BASE, ".usd", layered=True)
        self.assertEqual(info["version"], "v003")
        self.assertEqual(info["existing"][0], f"v001/{BASE}.usd")

    def test_unresolved(self):
        self.assertIsNone(DestinationPreview(LayoutStore(None)).destination_preview(self.project, BASE, ".mb"))
