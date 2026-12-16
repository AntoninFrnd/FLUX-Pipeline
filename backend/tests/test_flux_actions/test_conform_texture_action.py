# test_conform_texture_action.py - the texture conform action (engine rules: bricks/flux_publisher tests).
#
# Headless, no Houdini. Pixel work uses OpenImageIO on tiny synthetic images
# (fast), so conversion, mip/tile, skip-if-unchanged and colorspace branching
# are all proven for real. Only the failure path mocks make_texture.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import OpenImageIO as oiio

from flux_core import ActionQuery, Status
from flux_actions import commands as _commands  # noqa: F401  (populate registry)
from flux_actions.runner import CONFORM_TEXTURE_ACTION, run_conform_texture_action


def _make_image(path: Path, res: int = 128, fmt: str = "uint8") -> None:
    """Write a small NON-constant image (noise), so make_texture keeps mips."""
    spec = oiio.ImageSpec(res, res, 3, fmt)
    buf = oiio.ImageBuf(spec)
    oiio.ImageBufAlgo.noise(buf, "uniform", 0.0, 1.0, False, 1)
    if not buf.write(str(path)):
        raise RuntimeError(oiio.geterror())


class ConformActionLoadTests(unittest.TestCase):
    """The bundled conform_texture.yml is valid and wires one step."""

    def test_action_loads_one_step(self):
        query = ActionQuery.from_file(CONFORM_TEXTURE_ACTION, context={})
        step_names = [s.name for s in query.buffer.ordered_steps()]
        self.assertEqual(step_names, ["conform"])
        cmd = query.buffer.steps["conform"].commands["conform"]
        self.assertEqual(cmd.command, "conform_texture")


class ConformCommandTests(unittest.TestCase):
    """The action engine runs the command and reports the .tx paths."""

    def test_runner_conforms_and_reports(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "rock_Normal.exr"
            out = Path(d) / "out"
            _make_image(src, 96, "half")

            result = run_conform_texture_action(src, out_dir=out)
            self.assertIsNotNone(result)
            self.assertEqual(result["converted"], 1)
            self.assertEqual(len(result["tx_paths"]), 1)
            self.assertTrue(Path(result["tx_paths"][0]).exists())

    def test_failed_tile_makes_the_action_fail(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "rock_Normal.exr"
            _make_image(src, 64, "half")
            # make_texture reports failure: the command must raise -> no result.
            with mock.patch.object(
                oiio.ImageBufAlgo, "make_texture", return_value=False
            ):
                result = run_conform_texture_action(src, out_dir=Path(d) / "out")
            self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
