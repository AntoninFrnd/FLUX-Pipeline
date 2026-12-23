"""The Houdini scenes shipped with FLUX, read as bytes (no Houdini): nothing of the machine that saved them is left
inside."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

SCENES = Path(__file__).resolve().parents[2] / "resources" / "scenes" / "houdini"
AUTHOR = re.compile(rb"\n  author (\S+)")
USER_FOLDER = re.compile(rb"[A-Z]:[/\\]+Users[/\\]+([^/\\]+)", re.IGNORECASE)


class ShippedScenes(unittest.TestCase):
    def test_no_trace_of_the_machine_that_saved_them(self) -> None:
        for path in SCENES.rglob("*.hip"):
            scene = path.read_bytes()
            with self.subTest(scene=path.name):
                self.assertLessEqual(set(USER_FOLDER.findall(scene)), {b"Public"})
                for author in set(AUTHOR.findall(scene)):
                    self.assertTrue(author.startswith(b"flux@"), author)


if __name__ == "__main__":
    unittest.main()
