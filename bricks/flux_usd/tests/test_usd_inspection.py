"""What a file holds, read directly or through a small file that points at it."""

from __future__ import annotations

import unittest

from flux_usd import UsdFileError, inspect_file
from usd_scenes import CHARACTER, HEADER, UsdSceneTestCase


class InspectionTests(UsdSceneTestCase):
    def test_content(self):
        self.write("", "textures/skin.png")
        summary = inspect_file(self.write(CHARACTER))

        self.assertEqual(summary.root_prims, ["hero", "mtl"])
        self.assertEqual((summary.default_prim, summary.kind), ("hero", "assembly"))
        self.assertEqual((summary.up_axis, summary.meters_per_unit), ("Y", 1))
        self.assertEqual((summary.fps, summary.has_written_fps, summary.frame_range), (25, True, (1, 10)))
        self.assertEqual(summary.meshes, ["/hero/geo/body", "/hero/geo/cape"])
        self.assertEqual(summary.skeletons, ["/hero/skel"])
        self.assertEqual(summary.materials, ["/mtl/skin"])
        self.assertEqual(summary.cameras, ["/hero/rigCam"])

        texture = summary.external_files[0]
        self.assertEqual((texture.path, texture.is_absolute, texture.exists), ("textures/skin.png", False, True))

    def test_file_that_says_nothing(self):
        summary = inspect_file(self.write("#usda 1.0\n"))
        self.assertEqual((summary.default_prim, summary.fps, summary.has_written_fps), ("", 24, False))
        self.assertIsNone(summary.frame_range)

    def test_pointer_shows_the_version_it_reads(self):
        self.write(CHARACTER, "v003/hero.usda")
        header = HEADER.format(root="hero").replace("(\n", "(\n    subLayers = [@../v003/hero.usda@]\n", 1)
        summary = inspect_file(self.write(header, "live/hero.usda"))
        self.assertEqual(summary.skeletons, ["/hero/skel"])
        self.assertEqual([file.path for file in summary.external_files], ["../v003/hero.usda"])

    def test_republished_file_is_read_again(self):
        file = self.write(CHARACTER)
        inspect_file(file)
        file.write_text(HEADER.format(root="tree") + 'def Xform "tree" {}\n', encoding="utf-8")
        self.assertEqual(inspect_file(file).root_prims, ["tree"])

    def test_unreadable(self):
        with self.assertRaises(UsdFileError):
            inspect_file(self.write("not usd"))


if __name__ == "__main__":
    unittest.main()
