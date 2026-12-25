"""The file a software receives when the artist picks a link or one frame in the Folder Manager."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from routers import dcc


class PickedFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        (self.project / "live").mkdir()
        (self.project / "v002").mkdir()
        found = patch.object(dcc, "_existing_project", return_value=self.project)
        found.start()
        self.addCleanup(found.stop)

    def link(self, pattern: str) -> str:
        content = {"version": "v002", "target": "../v002/", "pattern": pattern}
        (self.project / "live/fx_live.link").write_text(json.dumps(content), encoding="utf-8")
        return "live/fx_live.link"

    def frames(self, *names: str) -> None:
        for name in names:
            (self.project / "v002" / name).write_bytes(b"x")

    def test_a_link_gives_the_file_it_names(self) -> None:
        self.frames("fx.1001.bgeo.sc", "fx.1002.bgeo.sc")
        self.assertEqual("v002/fx.1001.bgeo.sc", dcc._picked_rel_path("demo", self.link("fx.%04d.bgeo.sc")))
        self.assertEqual("v002/fx.1001.bgeo.sc", dcc._picked_rel_path("demo", self.link("fx.$F4.bgeo.sc")))
        self.assertEqual("live/a.abc", dcc._picked_rel_path("demo", "live/a.abc"))

    def test_a_link_to_nothing_is_said(self) -> None:
        with self.assertRaises(HTTPException):
            dcc._picked_rel_path("demo", self.link("fx.%04d.vdb"))

    def test_houdini_reads_the_whole_sequence(self) -> None:
        self.frames("fx.1001.bgeo.sc", "fx.1002.bgeo.sc", "alone.1001.vdb", "model.abc")
        cases = {"fx.1001.bgeo.sc": "fx.$F4.bgeo.sc", "alone.1001.vdb": "alone.1001.vdb", "model.abc": "model.abc"}
        for name, expected in cases.items():
            file = self.project / "v002" / name
            self.assertEqual(expected, Path(dcc._houdini_sequence(file, str(file))).name)


if __name__ == "__main__":
    unittest.main()
