"""The bundled manuals through the system door: FLUX_DOC of the workspace read from core.paths
at each call (ADR 0049). The copy rules are tested in bricks/flux_system/tests."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.constants import FLUX_ROOT_DIRS
from features.system import api as system_api
from features.system.api import FLOWS_FILENAME, FLOWS_SOURCE, MANUAL_FILENAME, MANUAL_SOURCE


class BundledManuals(unittest.TestCase):
    def test_bundled_manual_exists(self):
        self.assertIn(b"<title>Manuel de FLUX</title>", MANUAL_SOURCE.read_bytes()[:4096])

    def test_bundled_flows_manual_exists(self):
        self.assertIn(b"<title>FLUX Flows</title>", FLOWS_SOURCE.read_bytes()[:4096])

    def test_flux_doc_is_a_root_dir(self):
        self.assertIn("FLUX_DOC", FLUX_ROOT_DIRS)
        self.assertIn("FLUX_UPDATE", FLUX_ROOT_DIRS)


class Door(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_ensure_in_root_ships_both_manuals(self):
        source = self.root / "src.html"
        source.write_text("<html><title>Manuel de FLUX</title>v1</html>", encoding="utf-8")
        dest = system_api.ensure_manual_in_root(self.root, source)
        self.assertEqual(dest, self.root / "FLUX_DOC" / MANUAL_FILENAME)
        self.assertEqual((self.root / "FLUX_DOC" / FLOWS_FILENAME).read_bytes(), FLOWS_SOURCE.read_bytes())

    def test_flux_root_follows_core_paths(self):
        update = self.root / "FLUX_UPDATE"
        update.mkdir()
        (update / MANUAL_FILENAME).write_bytes(MANUAL_SOURCE.read_bytes())
        with mock.patch("core.paths.get_flux_root", return_value=self.root):
            self.assertEqual(system_api.ensure_manual_in_flux_root(), self.root / "FLUX_DOC" / MANUAL_FILENAME)
        self.assertFalse((update / MANUAL_FILENAME).exists())

    def test_no_flux_root_is_a_no_op(self):
        with mock.patch("core.paths.get_flux_root", return_value=None):
            self.assertIsNone(system_api.ensure_manual_in_flux_root())
            self.assertEqual(system_api.manual_path(), MANUAL_SOURCE)

    def test_falls_back_to_flux_doc_copy(self):
        (self.root / "FLUX_DOC").mkdir()
        copy = self.root / "FLUX_DOC" / FLOWS_FILENAME
        copy.write_text("<html>copy</html>", encoding="utf-8")
        with mock.patch("core.paths.get_flux_root", return_value=self.root), \
                mock.patch.object(system_api, "FLOWS_SOURCE", self.root / "nope.html"):
            self.assertEqual(system_api.manual_path("flows"), copy)


class ManualRoute(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from routers import system
        app = FastAPI()
        app.include_router(system.router, prefix="/system")
        self.client = TestClient(app)

    def test_serves_each_manual(self):
        self.assertIn("<title>Manuel de FLUX</title>", self.client.get("/system/manual").text)
        self.assertIn("<title>FLUX Flows</title>", self.client.get("/system/manual?doc=flows").text)

    def test_unknown_doc_is_refused(self):
        self.assertEqual(self.client.get("/system/manual?doc=../x").status_code, 422)

    def test_info_gives_the_flows_path(self):
        self.assertEqual(self.client.get("/system/manual-info").json()["flows_path"], str(FLOWS_SOURCE))


if __name__ == "__main__":
    unittest.main()
