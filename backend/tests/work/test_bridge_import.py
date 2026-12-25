"""A file sent from FLUX comes into the software in the way its extension asks for."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from dcc import bridge_import


class BridgeImportTests(unittest.TestCase):
    def test_the_extension_decides_how_the_file_comes_in(self) -> None:
        self.assertEqual(bridge_import.import_kind("substance_painter", Path("hero.FBX")), "mesh")
        self.assertEqual(bridge_import.import_kind("substance_painter", Path("bcol.exr")), "resource")
        self.assertEqual(bridge_import.import_kind("mari", Path("hero.abc")), "object")
        self.assertEqual(bridge_import.import_kind("zbrush", Path("hero.ztl")), "tool")
        self.assertEqual(bridge_import.import_kind("zbrush", Path("bcol.exr")), "")

    def test_a_file_the_software_cannot_read_is_never_sent(self) -> None:
        with (
            mock.patch.object(bridge_import, "SubstanceDesignerClient") as client,
            self.assertRaises(bridge_import.ImportFailedError),
        ):
            bridge_import.import_file("substance_designer", Path("scene.ma"))
        client.assert_not_called()

    def test_zbrush_is_freed_even_when_it_refuses(self) -> None:
        with mock.patch.object(bridge_import, "zbrush_client") as client:
            client.verb.return_value = {"ok": False, "error": "refus"}
            with self.assertRaisesRegex(bridge_import.ImportFailedError, "refus"):
                bridge_import.import_file("zbrush", Path("hero.obj"))
        client.release.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
