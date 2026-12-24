"""Images rendered by any Tractor job become a version of the shot (routers/render.py, publisher/frames_publish.py)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.tokens_store import save_tokens
from fastapi import FastAPI
from fastapi.testclient import TestClient
from features.publisher import api as publisher_api
from features.render import api as render_api
from flux_naming.tokens import build_default_tokens
from routers import render

NAME = "demo_010_0020"


class PublishRender(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "demo"
        self.root.mkdir()
        tokens = build_default_tokens()
        tokens["seqs"], tokens["shots"] = {"010": {}}, {"010": ["0020"]}
        save_tokens(self.root, tokens)
        self.versions = render_api.shot_render_folder(self.root, "010", "0020")

        app = FastAPI()
        app.include_router(render.router, prefix="/render")
        self.client = TestClient(app)
        self.journal = mock.Mock()
        patches = [
            mock.patch.object(render.project_utils, "project_exists", return_value=True),
            mock.patch.object(render.project_utils, "get_project_path", return_value=str(self.root)),
            mock.patch.object(render.config, "get_current_user", return_value="adam"),
            mock.patch("features.usd.api.read_frame_ranges", return_value={("010", "0020"): (1001, 1003)}),
            mock.patch("features.usd.api.render_name", return_value=NAME),
            mock.patch.object(publisher_api, "log_publish", self.journal),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def render(self, folder: Path, name: str, frames: tuple[int, ...] = (1001, 1002, 1003)) -> Path:
        folder.mkdir(parents=True)
        for frame in frames:
            (folder / f"{name}.{frame}.exr").write_text(f"image {frame}")
        return folder

    def publish(self, path: Path, **more: str):
        return self.client.post("/render/publish", json={"project": "demo", "path": str(path), **more})

    def live_target(self) -> str:
        link = self.versions / "live" / f"{NAME}_live.exr.link"
        return json.loads(link.read_text(encoding="utf-8"))["target"]

    def test_images_from_anywhere_are_copied_under_the_name_of_the_shot(self) -> None:
        source = self.render(self.root.parent / "tractor_out", "beauty")

        answer = self.publish(source, seq="010", shot="0020", note="sent from Tractor")

        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual(answer.json()["version"], "v001")
        self.assertEqual(answer.json()["warnings"], [])
        names = sorted(file.name for file in (self.versions / "v001").iterdir())
        self.assertEqual(names, [f"{NAME}.1001.exr", f"{NAME}.1002.exr", f"{NAME}.1003.exr"])
        self.assertIn("v001", self.live_target())
        self.assertEqual(len(list(source.iterdir())), 3)
        self.journal.assert_called_once()

    def test_images_already_in_a_version_of_the_shot_stay_there(self) -> None:
        folder = self.render(self.versions / "v004", NAME)

        answer = self.publish(folder)

        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual((answer.json()["version"], answer.json()["shot"]), ("v004", "0020"))
        self.assertIn("v004", self.live_target())
        self.assertEqual(self.publish(folder).status_code, 409)

    def test_a_copy_never_takes_the_folder_of_a_running_render(self) -> None:
        (self.versions / "v001" / "_job").mkdir(parents=True)
        source = self.render(self.root.parent / "out", "beauty")

        self.assertEqual(self.publish(source, seq="010", shot="0020").json()["version"], "v002")

    def test_an_unfinished_render_is_refused(self) -> None:
        holed = self.render(self.root.parent / "holed", "beauty", (1001, 1003))
        empty = self.render(self.root.parent / "empty", "beauty")
        (empty / "beauty.1002.exr").write_text("")

        self.assertIn("1002", self.publish(holed, seq="010", shot="0020").json()["detail"])
        self.assertIn("vide", self.publish(empty, seq="010", shot="0020").json()["detail"])
        self.assertFalse(self.versions.exists())

    def test_images_that_do_not_cover_the_shot_give_a_warning(self) -> None:
        source = self.render(self.root.parent / "short", "beauty", (1001, 1002))

        self.assertIn("1003", self.publish(source, seq="010", shot="0020").json()["warnings"][0])

    def test_images_outside_every_shot_ask_for_the_shot(self) -> None:
        source = self.render(self.root.parent / "lost", "beauty")

        self.assertEqual(self.publish(source).status_code, 400)


if __name__ == "__main__":
    unittest.main()
