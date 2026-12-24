"""The images of assets and shots are copied to a new folder, the project is only read."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_naming import layout
from flux_production.services.image_export import ImageExport, ImageOwner

HERO = ImageOwner(id="a1", kind="asset", type="char", name="hero")
SHOT = ImageOwner(id="s1", kind="shot", seq="010", name="0020")


class _Tokens:
    def load(self, project_path):
        return {"name": {"hero": "char"}, "seq": {"010": None}, "shot": {"010/0020": {}}}


def _write(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(path.name.encode())


class ImageExportTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name) / "demo"
        self.dest = Path(folder.name) / "out"
        self.dest.mkdir()
        self.images = ImageExport(_Tokens(), lambda project, rel: project / rel)

        hero = layout.asset_root(self.project, "char", "hero")
        _write(self.project / "_production/thumbnails/a1/ref/live.webp")
        _write(hero / "modeling/geo/ref/live.png")
        _write(hero / "modeling/geo/ref/v001.png")
        _write(hero / "look/ref/live.mp4")
        _write(layout.shot_root(self.project, "010", "0020", None) / "anim/ref/live.jpg")

    def _names(self, folder: Path) -> list[str]:
        files = [path for path in folder.rglob("*") if path.is_file()]
        return sorted(path.relative_to(folder).as_posix() for path in files)

    def test_thumbnail_and_latest_reference_of_each_task_without_videos(self):
        result = self.images.export(self.project, [HERO, SHOT], self.dest)

        self.assertEqual(result.count, 3)
        self.assertEqual(
            self._names(result.folder),
            ["010_0020/anim.jpg", "char_hero/modeling_geo.png", "char_hero/thumbnail.webp"],
        )

    def test_a_second_export_never_overwrites_the_first(self):
        first = self.images.export(self.project, [HERO], self.dest)
        second = self.images.export(self.project, [HERO], self.dest)

        self.assertEqual(first.folder.name, "demo_images")
        self.assertEqual(second.folder.name, "demo_images_2")

    def test_no_image_creates_nothing(self):
        empty = ImageOwner(id="a9", kind="asset", type="props", name="lamp")

        result = self.images.export(self.project, [empty], self.dest)

        self.assertEqual(result.count, 0)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_an_id_that_is_a_path_stays_in_the_thumbnails(self):
        _write(self.project.parent / "private/ref/live.png")
        crafted = ImageOwner(id="../../../private", kind="asset", type="props", name="lamp")

        self.assertEqual(self.images.export(self.project, [crafted], self.dest).count, 0)

    def test_a_missing_destination_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            self.images.export(self.project, [HERO], self.dest / "gone")


if __name__ == "__main__":
    unittest.main()
