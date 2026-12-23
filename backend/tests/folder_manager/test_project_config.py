# test_project_config.py - V8 U1: <project>/project.json auto (ADR 0006, 0011).

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

import main
from features.folder_manager import api as pc
from flux_folders.core import project_schema
from flux_folders.services.project_config import create_exclusive
from features.folder_manager.api import create_project
from core.project_setup import setup_path


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class EnsureProjectConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "PROJ"
        self.project.mkdir()
        self.path = self.project / "project.json"

    def tearDown(self):
        self._tmp.cleanup()

    def test_creates_with_defaults_and_houdini_units(self):
        config, warnings = pc.ensure_project_config(self.project)
        self.assertEqual(warnings, [])
        self.assertTrue((self.project / "_flux_setup" / "project.json").is_file())   # new layout (ADR 0054)
        self.assertEqual(config["usd"], {"meters_per_unit": 1.0, "up_axis": "Y"})
        self.assertEqual(config["schema_version"], project_schema.SCHEMA_VERSION)
        self.assertTrue(config["project_id"])
        self.assertEqual(pc.validate_project_config(config), [])

    def test_idempotent_keeps_project_id(self):
        first, _ = pc.ensure_project_config(self.project)
        path = pc.project_config_path(self.project)
        mtime = path.stat().st_mtime_ns
        second, _ = pc.ensure_project_config(self.project)
        self.assertEqual(first["project_id"], second["project_id"])
        self.assertEqual(path.stat().st_mtime_ns, mtime)  # no rewrite

    def test_heals_missing_keys_keeps_values(self):
        self.path.write_text(json.dumps({"project_id": "abc", "fps": 25, "usd": {"up_axis": "Z"}}), encoding="utf-8")
        config, warnings = pc.ensure_project_config(self.project)
        self.assertEqual(warnings, [])
        self.assertEqual(config["project_id"], "abc")
        self.assertEqual(config["fps"], 25)
        self.assertEqual(config["usd"], {"meters_per_unit": 1.0, "up_axis": "Z"})
        self.assertEqual(_read(self.path)["resolution"], [1920, 1080])

    def test_exclusive_create_never_overwrites(self):
        self.path.write_text(json.dumps({"project_id": "other"}), encoding="utf-8")
        self.assertFalse(create_exclusive(self.path, project_schema.default_project_config()))
        self.assertEqual(_read(self.path)["project_id"], "other")

    def test_corrupt_file_is_kept_aside(self):
        self.path.write_text("{not json", encoding="utf-8")
        config, warnings = pc.ensure_project_config(self.project)
        self.assertTrue(config["project_id"])
        self.assertTrue(any("illisible" in w for w in warnings))
        self.assertEqual(len(list(self.project.glob("project.corrupt-*.json"))), 1)

    def test_conflict_copy_oldest_project_id_wins(self):
        self.path.write_text(json.dumps({"project_id": "new", "created_at": "2026-09-16T10:00:00+00:00"}), encoding="utf-8")
        (self.project / "project-PC-MILO.json").write_text(
            json.dumps({"project_id": "old", "created_at": "2026-09-15T10:00:00+00:00"}), encoding="utf-8")
        config, warnings = pc.ensure_project_config(self.project)
        self.assertEqual(config["project_id"], "old")
        self.assertEqual(_read(self.path)["project_id"], "old")
        self.assertTrue(any("conflit" in w for w in warnings))
        # Conflict copy is never deleted by FLUX.
        self.assertTrue((self.project / "project-PC-MILO.json").is_file())

    def test_invalid_values_are_reported_not_fixed(self):
        self.path.write_text(json.dumps({"project_id": "abc", "usd": {"meters_per_unit": 1.0, "up_axis": "X"}}), encoding="utf-8")
        config, warnings = pc.ensure_project_config(self.project)
        self.assertEqual(config["usd"]["up_axis"], "X")
        self.assertTrue(any("invalide" in w for w in warnings))


class DirectProjectDirTests(unittest.TestCase):
    def test_rejects_parent_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "DOSSIER_PROJETS"
            (root / "PROJ").mkdir(parents=True)
            self.assertTrue(pc.is_direct_project_dir(root / "PROJ", root))
            self.assertFalse(pc.is_direct_project_dir(root / "..", root))
            self.assertFalse(pc.is_direct_project_dir(root / "MISSING", root))


class CreateProjectWritesConfigTests(unittest.TestCase):
    def test_create_project_writes_project_json(self):
        with tempfile.TemporaryDirectory() as d:
            path = create_project("demo", projects_root=Path(d))
            self.assertTrue(setup_path(path, "project.json").is_file())
            self.assertEqual(pc.validate_project_config(_read(setup_path(path, "project.json"))), [])


class ProjectConfigRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)

    def setUp(self):
        # Role gates are tested in tests/roles; here the active user may edit the project.
        p = mock.patch("features.roles.api.require", return_value=None)
        p.start()
        self.addCleanup(p.stop)

    def test_config_route_creates_on_first_open(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "PROJ").mkdir()
            with mock.patch("routers.folder_manager.get_project_path", side_effect=lambda n: Path(d) / n), \
                    mock.patch("routers.folder_manager.get_projects_dir", return_value=Path(d)):
                r = self.client.get("/folder/projects/PROJ/config")
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.json()["config"]["project_id"])
                self.assertTrue(setup_path(Path(d) / "PROJ", "project.json").is_file())

    def test_config_route_404(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("routers.folder_manager.get_project_path", side_effect=lambda n: Path(d) / n), \
                    mock.patch("routers.folder_manager.get_projects_dir", return_value=Path(d)):
                r = self.client.get("/folder/projects/NOPE/config")
                self.assertEqual(r.status_code, 404)

    def test_config_route_returns_the_schema_of_the_settings_window(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "PROJ").mkdir()
            with mock.patch("routers.folder_manager.get_project_path", side_effect=lambda n: Path(d) / n), \
                    mock.patch("routers.folder_manager.get_projects_dir", return_value=Path(d)):
                schema = self.client.get("/folder/projects/PROJ/config").json()["schema"]
                self.assertEqual(schema["properties"]["fps"]["title"], "FPS")
                self.assertTrue(schema["properties"]["project_id"]["x-flux-hidden"])

    def test_put_config_merges_settings_and_keeps_identity(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "PROJ").mkdir()
            with mock.patch("routers.folder_manager.get_project_path", side_effect=lambda n: Path(d) / n), \
                    mock.patch("routers.folder_manager.get_projects_dir", return_value=Path(d)):
                before = self.client.get("/folder/projects/PROJ/config").json()["config"]
                r = self.client.put("/folder/projects/PROJ/config", json={"settings": {
                    "fps": 25, "usd": {"meters_per_unit": 0.01, "up_axis": "Y"}, "project_id": "hacked"}})
                self.assertEqual(r.status_code, 200)
                cfg = _read(setup_path(Path(d) / "PROJ", "project.json"))
                self.assertEqual(cfg["fps"], 25)
                self.assertEqual(cfg["usd"]["meters_per_unit"], 0.01)
                self.assertEqual(cfg["project_id"], before["project_id"])
                self.assertEqual(cfg["resolution"], before["resolution"])

    def test_software_versions_are_saved_and_the_installed_ones_listed(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "PROJ").mkdir()
            with mock.patch("routers.folder_manager.get_project_path", side_effect=lambda n: Path(d) / n), \
                    mock.patch("routers.folder_manager.get_projects_dir", return_value=Path(d)), \
                    mock.patch("features.launcher.api.installed_versions", return_value={"maya": ["2025"]}):
                chosen = {"software_versions": {"maya": "2025"}, "rez_packages": {"maya": "maya-2025"}}
                self.assertEqual(
                    self.client.put("/folder/projects/PROJ/config", json={"settings": chosen}).status_code, 200)
                body = self.client.get("/folder/projects/PROJ/config").json()
                self.assertEqual(body["config"]["software_versions"], {"maya": "2025"})
                self.assertEqual(body["config"]["rez_packages"], {"maya": "maya-2025"})
                self.assertEqual(body["installed_versions"], {"maya": ["2025"]})

    def test_put_config_rejects_invalid_values(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "PROJ").mkdir()
            with mock.patch("routers.folder_manager.get_project_path", side_effect=lambda n: Path(d) / n), \
                    mock.patch("routers.folder_manager.get_projects_dir", return_value=Path(d)):
                r = self.client.put("/folder/projects/PROJ/config", json={"settings": {"fps": -1}})
                self.assertEqual(r.status_code, 400)
                self.assertEqual(_read(setup_path(Path(d) / "PROJ", "project.json"))["fps"], 24)


if __name__ == "__main__":
    unittest.main()
