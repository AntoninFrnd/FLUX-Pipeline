"""Which parts of a moving cache have their normals computed again at the USD publish. Houdini is faked."""

from __future__ import annotations

import importlib
import sys
import unittest
from unittest import mock

try:
    import numpy as np
except ImportError:
    np = None

MODULE = "dcc.houdini.houdini_moving_normals"


@unittest.skipIf(np is None, "numpy comes with Houdini, the backend does not need it")
class PartsLeftBehindTest(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(sys.modules, {"hou": mock.MagicMock()})
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.modules.pop(MODULE, None)
        self.module = importlib.import_module(MODULE)
        self.rest = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0]], np.float32)
        self.turned = self.rest[:, [1, 2, 0]]
        self.up = np.array([[0, 0, 1]] * 3, np.float32)

    def _left_behind(self, moved: np.ndarray, normals: np.ndarray) -> list[int]:
        """Part 7 stays still beside part 4, which moves."""
        parts = np.array([4, 4, 4, 7, 7, 7])
        points = [np.vstack([self.rest, self.rest]), np.vstack([moved, self.rest])]
        return self.module.parts_left_behind(
            parts, points, [np.vstack([self.up, self.up]), np.vstack([normals, self.up])]
        )

    def test_a_part_that_turns_without_its_normals_is_found(self) -> None:
        self.assertEqual(self._left_behind(self.turned, self.up), [4])

    def test_normals_that_follow_are_kept(self) -> None:
        self.assertEqual(self._left_behind(self.turned, self.up[:, [1, 2, 0]]), [])

    def test_a_part_that_slides_keeps_its_normals(self) -> None:
        self.assertEqual(self._left_behind(self.rest + 5, self.up), [])


if __name__ == "__main__":
    unittest.main()
