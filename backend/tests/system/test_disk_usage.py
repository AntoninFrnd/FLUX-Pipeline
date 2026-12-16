# Disk page through the system door: DOSSIER_PROJETS read from core.paths at each call.
# The index rules themselves are tested in bricks/flux_system/tests.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.system import api as system_api


def _write(p: Path, size: int) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\0" * size)


class DiskUsageDoor(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.projects_dir = Path(tmp.name)
        _write(self.projects_dir / "PROJ_A" / "a.abc", 2000)
        _write(self.projects_dir / "PROJ_B" / "big.exr", 10000)
        patcher = mock.patch("core.paths.get_projects_dir", return_value=self.projects_dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_refresh_then_scan_follow_core_paths(self) -> None:
        self.assertEqual(system_api.refresh_disk_usage(author="adam")["file_count"], 2)
        view = system_api.scan_disk_usage(limit=10)
        self.assertEqual(view["top_files"][0]["rel"], "PROJ_B/big.exr")
        self.assertEqual(view["root"], str(self.projects_dir))
        self.assertEqual(view["scanned_by"], "adam")

    def test_index_lives_in_the_project_setup_folder(self) -> None:
        system_api.refresh_disk_usage(project="PROJ_A", author="adam")
        path = system_api.pipeline_index_path(self.projects_dir / "PROJ_A")
        self.assertEqual(path, self.projects_dir / "PROJ_A" / "_flux_setup" / "pipeline_index.json")
        index = system_api.load_pipeline_index(self.projects_dir / "PROJ_A")
        self.assertIsNotNone(index)
        self.assertEqual([row[0] for row in index["files"]], ["a.abc"])

    def test_routes(self) -> None:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from routers import system

        app = FastAPI()
        app.include_router(system.router, prefix="/system")
        client = TestClient(app)
        with mock.patch("core.config.get_current_user", return_value="bob"):
            self.assertEqual(client.post("/system/disk-usage/refresh").json()["scanned_by"], "bob")
        self.assertEqual(client.get("/system/disk-usage?project=PROJ_A").json()["file_count"], 1)
        self.assertEqual(client.get("/system/disk-usage?limit=0").status_code, 400)


if __name__ == "__main__":
    unittest.main()
