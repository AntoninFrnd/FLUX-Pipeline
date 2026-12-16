"""The manuals land in FLUX_DOC, are refreshed when they change, and the old copy in FLUX_UPDATE goes only when it is
the FLUX manual (ADR 0049)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_system.services.manual_shelf import (
    FLOWS_FILENAME,
    MANUAL_FILENAME,
    ManualShelf,
    ensure_manual,
    remove_legacy_manual,
)


class EnsureManualTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "src.html"
        self.source.write_text("<html><title>Manuel de FLUX</title>v1</html>", encoding="utf-8")
        self.flows = self.root / "flows.html"
        self.flows.write_text("<html><title>FLUX Flows</title></html>", encoding="utf-8")
        self.doc = self.root / "FLUX_DOC"
        self.update = self.root / "FLUX_UPDATE"

    def shelf(self, source=None, doc_dir=None):
        return ManualShelf(source or self.source, self.flows, doc_dir=lambda: doc_dir, update_dir=lambda: self.update)

    def test_copies_when_missing(self):
        destination = ensure_manual(self.doc, self.source)
        self.assertEqual(destination, self.doc / MANUAL_FILENAME)
        self.assertIn("v1", destination.read_text(encoding="utf-8"))

    def test_refreshes_when_different(self):
        ensure_manual(self.doc, self.source)
        self.source.write_text("<html>v2</html>", encoding="utf-8")
        self.assertEqual(ensure_manual(self.doc, self.source).read_text(encoding="utf-8"), "<html>v2</html>")

    def test_missing_source_is_a_no_op(self):
        self.assertIsNone(ensure_manual(self.doc, self.root / "nope.html"))
        self.assertFalse(self.doc.exists())

    def test_identical_legacy_copy_removed(self):
        self.update.mkdir()
        (self.update / MANUAL_FILENAME).write_bytes(self.source.read_bytes())
        ensure_manual(self.doc, self.source, legacy_dir=self.update)
        self.assertFalse((self.update / MANUAL_FILENAME).exists())
        self.assertTrue((self.doc / MANUAL_FILENAME).is_file())

    def test_older_flux_manual_removed(self):
        self.update.mkdir()
        (self.update / MANUAL_FILENAME).write_text("<head><title>Manuel de FLUX</title></head>old", encoding="utf-8")
        self.assertTrue(remove_legacy_manual(self.update, self.source))

    def test_foreign_file_with_the_same_name_kept(self):
        self.update.mkdir()
        foreign = self.update / MANUAL_FILENAME
        foreign.write_text("<html>notes perso</html>", encoding="utf-8")
        self.assertFalse(remove_legacy_manual(self.update, self.source))
        self.assertTrue(foreign.is_file())

    def test_installers_in_flux_update_untouched(self):
        self.update.mkdir()
        installer = self.update / "FLUX Setup 1.2.3.exe"
        installer.write_bytes(b"MZ")
        ensure_manual(self.doc, self.source, legacy_dir=self.update)
        self.assertTrue(installer.is_file())

    def test_ensure_in_root_ships_both_manuals(self):
        destination = self.shelf().ensure_in_root(self.root)
        self.assertEqual(destination, self.doc / MANUAL_FILENAME)
        self.assertEqual((self.doc / FLOWS_FILENAME).read_bytes(), self.flows.read_bytes())

    def test_no_workspace_yet_is_a_no_op(self):
        self.assertIsNone(self.shelf(doc_dir=None).ensure_in_workspace())
        self.assertFalse(self.doc.exists())

    def test_workspace_copy_and_legacy_cleanup(self):
        self.update.mkdir()
        (self.update / MANUAL_FILENAME).write_bytes(self.source.read_bytes())
        self.assertEqual(self.shelf(doc_dir=self.doc).ensure_in_workspace(), self.doc / MANUAL_FILENAME)
        self.assertFalse((self.update / MANUAL_FILENAME).exists())

    def test_manual_path_prefers_the_bundled_copy(self):
        self.doc.mkdir()
        (self.doc / MANUAL_FILENAME).write_text("copy", encoding="utf-8")
        self.assertEqual(self.shelf(doc_dir=self.doc).manual_path(), self.source)
        self.assertEqual(self.shelf(doc_dir=self.doc).manual_path("flows"), self.flows)

    def test_manual_path_falls_back_to_the_workspace_copy(self):
        self.doc.mkdir()
        copy = self.doc / MANUAL_FILENAME
        copy.write_text("copy", encoding="utf-8")
        shelf = self.shelf(source=self.root / "nope.html", doc_dir=self.doc)
        self.assertEqual(shelf.manual_path(), copy)
        self.assertIsNone(self.shelf(source=self.root / "nope.html", doc_dir=None).manual_path())


if __name__ == "__main__":
    unittest.main()
