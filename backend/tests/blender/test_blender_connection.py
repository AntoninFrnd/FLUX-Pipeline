"""Blender: installing the bridge, publishing through it, and the links FLUX resolves for it."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from dcc.blender import autostart
from dcc.blender.blender_export import BlenderPublish, BlenderPublishError, publish_blender
from features.importer.api import picked_file


class FakeBlender:
    """Writes what it is asked, or answers *error*."""

    def __init__(self, error: str = "", content: bytes = b"data") -> None:
        self.error = error
        self.content = content
        self.asked: dict[str, Any] = {}

    def verb(self, payload: dict[str, Any], timeout: float = 600.0) -> dict[str, Any]:
        self.asked = payload
        if self.error:
            return {"ok": False, "error": self.error}
        Path(payload["path"]).write_bytes(self.content)
        return {"ok": True}


class PublishTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name) / "demo"
        self.project.mkdir()
        journal = patch("dcc.blender.blender_export.log_publish")
        journal.start()
        self.addCleanup(journal.stop)

    def request(self, filename: str = "demo_char_hero_geo_modeling_main", extension: str = ".abc") -> BlenderPublish:
        return BlenderPublish(self.project, "demo", filename, extension, "someone", selected=True, frames=(1, 10))

    def test_each_publish_is_the_next_version(self) -> None:
        blender = FakeBlender()
        first = publish_blender(self.request(), blender)  # type: ignore[arg-type]
        second = publish_blender(self.request(), blender)  # type: ignore[arg-type]

        self.assertEqual(("v001", "v002"), (first.version_name, second.version_name))
        self.assertTrue(second.path.is_file())
        self.assertEqual((True, (1, 10)), (blender.asked["selected"], blender.asked["frames"]))
        self.assertEqual([], list(self.project.rglob("*_TMP*")))

    def test_the_usd_of_an_asset_is_under_its_name(self) -> None:
        blender = FakeBlender()
        publish_blender(self.request(), blender)  # type: ignore[arg-type]
        self.assertEqual("/hero", blender.asked["root"])

        publish_blender(self.request("demo_sq010_sh0010_anim_blocking_main"), blender)  # type: ignore[arg-type]
        self.assertEqual("/root", blender.asked["root"])

    def test_a_refusal_publishes_nothing(self) -> None:
        for blender in (FakeBlender(error="Rien n'est selectionne"), FakeBlender(content=b"")):
            with self.assertRaises(BlenderPublishError):
                publish_blender(self.request(), blender)  # type: ignore[arg-type]
        self.assertEqual([], list(self.project.rglob("*.abc")))

    def test_an_unknown_format_is_refused(self) -> None:
        with self.assertRaises(BlenderPublishError):
            publish_blender(self.request(extension=".xyz"), FakeBlender())  # type: ignore[arg-type]


class InstallTest(unittest.TestCase):
    def test_every_version_gets_the_bridge(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            appdata = Path(folder, "appdata")
            programs = Path(folder, "programs")
            (appdata / "Blender Foundation/Blender/4.4").mkdir(parents=True)
            (programs / "Blender Foundation/Blender 5.0/5.0").mkdir(parents=True)

            with patch.dict(os.environ, {"APPDATA": str(appdata), "PROGRAMFILES": str(programs)}):
                os.environ.pop("BLENDER_USER_SCRIPTS", None)
                self.assertFalse(autostart.is_installed())
                self.assertTrue(autostart.install()["success"])
                self.assertTrue(autostart.is_installed())
                versions = [path.parts[-4] for path in appdata.rglob("flux_blender_bridge.py")]
                self.assertEqual(["4.4", "5.0"], sorted(versions))

                self.assertTrue(autostart.uninstall()["success"])
                self.assertFalse(autostart.is_installed())


class LinkTest(unittest.TestCase):
    def test_a_link_to_udim_tiles_gives_the_first_one(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            live = Path(folder, "live")
            version = Path(folder, "v002")
            live.mkdir()
            version.mkdir()
            for tile in (1001, 1002):
                for extension in ("jpg", "png", "tga"):
                    (version / f"bcol_v002.{tile}.{extension}").write_bytes(b"x")
            link = live / "bcol_live.png.link"
            content = {"version": "v002", "target": "../v002/", "pattern": "bcol_v002.<UDIM>.png"}
            link.write_text(json.dumps(content), encoding="utf-8")

            found = picked_file(link)

            self.assertTrue(str(found["path"]).endswith(".1001.png"), found)


if __name__ == "__main__":
    unittest.main()
