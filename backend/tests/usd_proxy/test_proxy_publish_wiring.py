# test_proxy_publish_wiring.py - the opt-in USD proxy hook after a publish.
#
# Written by the publish engine beside the version, reported by the publish route. Off by default, and a proxy that
# fails never breaks the publish.

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pxr import Usd, UsdGeom, Vt

from core.publish_store import live_pointer
from routers import publish
from features.usd.proxy import is_usd_asset
from features.usd.publish_hooks import generate_proxy_layer


def _make_grid_usd(path: Path, n: int) -> None:
    stage = Usd.Stage.CreateNew(str(path))
    root = UsdGeom.Xform.Define(stage, "/Asset")
    stage.SetDefaultPrim(root.GetPrim())
    mesh = UsdGeom.Mesh.Define(stage, "/Asset/Geo")
    pts = [(float(c), float(r), 0.0) for r in range(n + 1) for c in range(n + 1)]
    counts, idx = [], []
    for r in range(n):
        for c in range(n):
            a = r * (n + 1) + c
            counts.append(4)
            idx += [a, a + 1, a + n + 2, a + n + 1]
    mesh.CreatePointsAttr(Vt.Vec3fArray(pts))
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray(counts))
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray(idx))
    stage.GetRootLayer().Save()


class IsUsdAssetTests(unittest.TestCase):
    def test_usd_yes_others_no(self):
        for name in ("a.usd", "a.usda", "a.usdc", "A.USD"):
            self.assertTrue(is_usd_asset(Path(name)), name)
        for name in ("a.mb", "a.exr", "a.abc", "a.tx"):
            self.assertFalse(is_usd_asset(Path(name)), name)


class GenerateProxyTests(unittest.TestCase):
    """The proxy the publish engine writes beside a version."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.version = Path(tmp.name) / "v001" / "asset_v001.usda"
        self.version.parent.mkdir()
        _make_grid_usd(self.version, 50)

    def generate(self, enabled: str = "1") -> str | None:
        """Called like the publish engine does, while an event loop runs."""

        async def publish_step() -> str | None:
            return generate_proxy_layer(self.version)[0]

        with mock.patch.dict("os.environ", {"FLUX_PROXY_USD": enabled}):
            return asyncio.run(publish_step())

    def test_the_switch_off_makes_none(self) -> None:
        self.assertIsNone(self.generate("0"))
        self.assertIsNone(publish._proxy_of(self.version))

    def test_it_is_written_beside_the_version_and_reported(self) -> None:
        proxy = self.generate()
        self.assertTrue(Path(str(proxy)).is_file())
        self.assertEqual(Path(str(proxy)).parent, self.version.parent)
        self.assertEqual(publish._proxy_of(self.version), proxy)

        dest = self.version.parent.parent
        live_pointer.write_live(dest, "asset", ".usda", self.version, 1, live_pointer.MODE_LAYER)
        self.assertEqual(publish._proxy_of(live_pointer.live_path(dest, "asset", ".usda")), proxy)

    def test_a_failure_is_no_proxy(self) -> None:
        with mock.patch("flux_actions.runner.run_generate_proxy_action", side_effect=RuntimeError("boom")):
            self.assertIsNone(self.generate())
        self.assertIsNone(publish._proxy_of(self.version))

    def test_another_format_has_none(self) -> None:
        self.assertIsNone(publish._proxy_of(self.version.with_suffix(".mb")))


if __name__ == "__main__":
    unittest.main()
