"""The public door of the USD block: every listed name exists, and importing it loads nothing."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from features.usd import api

_BACKEND = Path(__file__).resolve().parents[2]


class UsdApiTests(unittest.TestCase):
    def test_every_public_name_resolves(self) -> None:
        for name in api.__all__:
            with self.subTest(name=name):
                self.assertIsNotNone(getattr(api, name))

    def test_unknown_name_is_refused(self) -> None:
        with self.assertRaises(AttributeError):
            api.no_such_function

    def test_a_patch_on_the_real_function_is_seen(self) -> None:
        with mock.patch("features.usd.shot_farm.write_farm_copy", return_value="patched"):
            self.assertEqual(api.write_stage(), "patched")

    def test_import_and_dcc_data_classes_need_no_pxr(self) -> None:
        code = ("import sys; from features.usd.api import LightAsset, MeshData; "
                "sys.exit(any(m == 'pxr' or m.startswith('pxr.') for m in sys.modules))")
        proc = subprocess.run([sys.executable, "-c", code], cwd=_BACKEND, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
