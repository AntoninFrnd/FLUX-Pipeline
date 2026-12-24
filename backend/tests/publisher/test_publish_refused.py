# test_publish_refused.py - a publish that would lie says why: empty file, USD in several files, LIVE held open.

from __future__ import annotations

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from core.publish_store import live_pointer, modif_log, publish_layout
from fastapi.testclient import TestClient
from features.publisher.api import PublishError, copy_publish
from pxr import Sdf, Usd, UsdGeom

import main

BASE = "proj_char_dingo_geo_model_main"


class PublishRefused(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.export = self.root / "export"
        self.export.mkdir()
        self.dest = self.root / "PROJ" / "main"

        self.journal = mock.Mock()
        for patch in (
            mock.patch("features.publisher.api.log_publish", self.journal),
            mock.patch("features.usd.api.after_usd_publish", create=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def _publish(self, source: Path) -> Path:
        return copy_publish(source, self.dest, f"{BASE}{source.suffix}", "note", "ADAM", "PROJ")

    def _source(self, name: str, content: str) -> Path:
        path = self.export / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_an_empty_file_writes_nothing(self) -> None:
        with self.assertRaisesRegex(PublishError, "vide"):
            self._publish(self._source("a.fbx", ""))
        self.assertFalse(self.dest.exists())
        self.journal.assert_not_called()

    def test_an_unreadable_usd_writes_nothing(self) -> None:
        with self.assertRaisesRegex(PublishError, "lisible"):
            self._publish(self._source("a.usda", "not a layer"))
        self.assertFalse(self.dest.exists())

    def _usd_with(self, asset: str) -> Path:
        path = self.export / "root.usda"
        stage = Usd.Stage.CreateNew(str(path))
        prim = UsdGeom.Xform.Define(stage, "/dingo").GetPrim()
        prim.CreateAttribute("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(asset))
        stage.Save()
        return path

    def test_a_usd_with_a_payload_beside_it_is_refused(self) -> None:
        payload = Usd.Stage.CreateNew(str(self.export / "geo.usdc"))
        payload.SetDefaultPrim(UsdGeom.Cube.Define(payload, "/dingo").GetPrim())
        payload.Save()
        root = Usd.Stage.CreateNew(str(self.export / "root.usda"))
        root.DefinePrim("/dingo").GetPayloads().AddPayload("./geo.usdc")
        root.Save()

        with self.assertRaisesRegex(PublishError, "geo.usdc"):
            self._publish(self.export / "root.usda")
        self.assertFalse(self.dest.exists())

    def test_a_udim_texture_beside_the_usd_is_refused(self) -> None:
        self._source("skin.1001.png", "x")
        with self.assertRaisesRegex(PublishError, "UDIM"):
            self._publish(self._usd_with("./skin.<UDIM>.png"))

    def test_a_usd_that_loses_nothing_is_published(self) -> None:
        self._source("skin.png", "x")
        absolute = (self.export / "skin.png").as_posix()
        for asset in (absolute, "./never_existed.png", "../elsewhere/skin.png"):
            with self.subTest(asset=asset):
                (self.export / "root.usda").unlink(missing_ok=True)
                self.assertTrue(self._publish(self._usd_with(asset)).is_file())

    def test_a_held_live_is_said_after_the_version_is_written(self) -> None:
        self._publish(self._source("a.fbx", "one"))
        with mock.patch.object(live_pointer, "write_live", return_value=None):
            with self.assertRaisesRegex(PublishError, "v002 est écrite"):
                self._publish(self._source("a.fbx", "two"))

        self.assertTrue((self.dest / "v002" / f"{BASE}_v002.fbx").is_file())
        self.assertEqual(self.journal.call_count, 2)
        self.assertEqual(len(modif_log.read_logs(self.dest)), 2)

    def test_the_route_answers_the_reason(self) -> None:
        source = self._source(f"{BASE}.fbx", "")
        body = {"source_path": str(source), "project_name": "PROJ", "user": "ADAM"}
        (self.root / "PROJ").mkdir()
        with (
            mock.patch("routers.publish.get_project_path", return_value=self.root / "PROJ"),
            mock.patch("core.publish_store.resolve.resolve_publish_path", return_value=self.dest),
        ):
            answer = TestClient(main.app).post("/publish", json=body).json()
        self.assertFalse(answer["success"])
        self.assertIn("vide", answer["message"])


class RenderedInPlace(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dest = Path(folder.name) / "main"

    def test_nothing_written_or_an_empty_file_is_removed(self) -> None:
        version = publish_layout.reserve_version(self.dest, BASE, ".abc")
        self.assertIn("aucun", publish_layout.rendered_problem(self.dest, BASE, ".abc", version))

        version = publish_layout.reserve_version(self.dest, BASE, ".abc")
        rendered = publish_layout.flat_version_path(self.dest, BASE, version, ".abc")
        rendered.write_bytes(b"")
        self.assertIn("vide", publish_layout.rendered_problem(self.dest, BASE, ".abc", version))
        self.assertFalse(rendered.exists())

    def test_an_empty_frame_refuses_the_sequence(self) -> None:
        version = publish_layout.reserve_version(self.dest, BASE, ".exr")
        folder = publish_layout.sequence_folder(self.dest, BASE, version)
        (folder / "a.1001.exr").write_bytes(b"x")
        self.assertEqual(publish_layout.rendered_problem(self.dest, BASE, ".exr", version, is_sequence=True), "")
        (folder / "a.1002.exr").write_bytes(b"")
        problem = publish_layout.rendered_problem(self.dest, BASE, ".exr", version, is_sequence=True)
        self.assertIn("a.1002.exr", problem)


class NotesAtOnce(unittest.TestCase):
    def test_no_note_is_lost(self) -> None:
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(8) as pool:
            for number in range(24):
                pool.submit(modif_log.append_log, Path(folder), BASE, f"v{number:03d}", "note", "ADAM")
            pool.shutdown()
            self.assertEqual(len(modif_log.read_logs(Path(folder))), 24)


if __name__ == "__main__":
    unittest.main()
