"""features.review.api: the door plugs the Keyframe exe of the user settings into flux_review.

The engine is tested in bricks/flux_review/tests; here only what the door adds.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.review import api


class ReviewDoorTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.exe = Path(self._tmp.name) / "KeyframePro.exe"
        self.exe.write_bytes(b"")

    def test_status_reads_the_exe_of_the_settings(self):
        with mock.patch("core.config.get_dcc_exe", return_value=str(self.exe)) as get_exe:
            st = api.status()
        get_exe.assert_called_with("keyframe")
        self.assertEqual((st["installed"], st["exe"], st["flavor"]), (True, str(self.exe), "pro"))

    def test_nothing_openable_is_a_keyframe_error(self):
        with self.assertRaises(api.KeyframeError) as ctx:
            api.open_media([{"path": str(Path(self._tmp.name) / "notes.txt"), "label": ""}])
        self.assertEqual(ctx.exception.code, "nothing_to_open")


if __name__ == "__main__":
    unittest.main()
