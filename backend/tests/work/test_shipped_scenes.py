"""The Houdini scenes shipped with FLUX, read as bytes (no Houdini): their render passes find their settings and
nothing of the machine that saved them is left inside."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

SCENES = Path(__file__).resolve().parents[2] / "resources" / "scenes" / "houdini"
RENDER_SCENES = ("flux_template_sequence_render.hip", "work/render.hip")
SHOTS = (b"shot001", b"shot002", b"shot003")

PASS_SETTINGS = re.compile(rb'chs\(\\*"\.\./(\w+)/primpath\\*"\)')
SHUTTER_SETTINGS = re.compile(rb'1 - ch\(\\*"\.\./(\w+)/enablemblur\\*"\)')
STAGE_NODE = re.compile(rb"stage/(\w+)\.init")
AUTHOR = re.compile(rb"\n  author (\S+)")
USER_FOLDER = re.compile(rb"[A-Z]:[/\\]+Users[/\\]+([^/\\]+)", re.IGNORECASE)


class ShippedScenes(unittest.TestCase):
    def test_render_nodes_point_to_existing_settings(self) -> None:
        for name in RENDER_SCENES:
            scene = (SCENES / name).read_bytes()
            nodes = set(STAGE_NODE.findall(scene))
            passes = set(PASS_SETTINGS.findall(scene))
            shutters = set(SHUTTER_SETTINGS.findall(scene))
            with self.subTest(scene=name):
                self.assertLessEqual(passes | shutters, nodes)
                for shot in SHOTS:
                    self.assertIn(b"render_settings_" + shot, passes)
                    self.assertIn(b"render_settings_" + shot, shutters)

    def test_no_trace_of_the_machine_that_saved_them(self) -> None:
        for path in SCENES.rglob("*.hip"):
            scene = path.read_bytes()
            with self.subTest(scene=path.name):
                self.assertLessEqual(set(USER_FOLDER.findall(scene)), {b"Public"})
                for author in set(AUTHOR.findall(scene)):
                    self.assertTrue(author.startswith(b"flux@"), author)


if __name__ == "__main__":
    unittest.main()
