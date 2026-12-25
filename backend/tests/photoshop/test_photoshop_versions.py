"""Photoshop is found whatever its version, and a deep document still gives an eight-bit file."""

from __future__ import annotations

import sys
import types
import unittest
from unittest import mock

from dcc.photoshop import client, photoshop_export


class AttachTests(unittest.TestCase):
    def test_the_open_version_is_found_among_the_installed_ones(self) -> None:
        opened = object()

        def active(name: str, dynamic: bool) -> object:
            del dynamic
            if name != "Photoshop.Application.210":
                raise OSError("not running")
            return opened

        library = types.ModuleType("comtypes.client")
        library.__dict__["GetActiveObject"] = active
        package = types.ModuleType("comtypes")
        package.__dict__["client"] = library
        with mock.patch.dict(sys.modules, {"comtypes": package, "comtypes.client": library}):
            self.assertIs(client._active_photoshop(), opened)


class WriteCopyTests(unittest.TestCase):
    def test_a_deep_document_is_reduced_on_a_copy_for_a_tga(self) -> None:
        app = mock.Mock()
        app.activeDocument.bitsPerChannel = 16
        photoshop_export._write_copy(app, "C:/out/a.tga", object())
        app.activeDocument.saveAs.assert_not_called()
        self.assertEqual(app.activeDocument.bitsPerChannel, 16)
        app.activeDocument.duplicate.return_value.saveAs.assert_called_once()
        app.activeDocument.duplicate.return_value.close.assert_called_once()

    def test_a_large_document_is_not_saved_as_a_psd(self) -> None:
        app = mock.Mock()
        photoshop_export._write_copy(app, "C:/out/a.psb", mock.Mock(maximizeCompatibility=True))
        app.activeDocument.saveAs.assert_not_called()
        self.assertIn("C:/out/a.psb", app.doJavaScript.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
