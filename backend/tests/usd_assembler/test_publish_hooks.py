# ADR 0019: after a USD publish, the proxy layer is written beside the immutable
# version and the asset (component) references it, so proxies stop being orphans.

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pxr import Usd, UsdGeom, Vt

from core import tokens_store as tok
from features.publisher.api import publish_file
from core.publish_store.publish_layout import flat_version_path
from features.usd.publish_hooks import proxy_sibling
from features.usd_assembler.component_auto import component_last
from flux_naming import layout
from flux_naming import tokens as naming_tokens

_BASE = "proj_char_utah_geo_modeling_main"
_TOKENS = {"project": "proj", "type": "char", "name": "utah", "step": "geo", "task": "modeling",
           "variant": "main"}


def _grid(stage: Usd.Stage, path: str, n: int = 24) -> None:
    mesh = UsdGeom.Mesh.Define(stage, path)
    points = [(float(c), float(r), 0.0) for r in range(n + 1) for c in range(n + 1)]
    counts, indices = [], []
    for r in range(n):
        for c in range(n):
            a = r * (n + 1) + c
            counts.append(4)
            indices += [a, a + 1, a + n + 2, a + n + 1]
    mesh.CreatePointsAttr(Vt.Vec3fArray(points))
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray(counts))
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray(indices))


class ProxyReachesTheAsset(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.project = self.root / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["name"]["utah"] = "char"
        tok.save_tokens(self.project, tokens)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _publish_geo(self) -> Path:
        """Copy publish of a geo layer; returns its immutable v001 file."""
        src = self.root / f"{_BASE}.usda"
        stage = Usd.Stage.CreateNew(str(src))
        stage.SetDefaultPrim(UsdGeom.Xform.Define(stage, "/utah").GetPrim())
        _grid(stage, "/utah/geo/render/body")
        stage.GetRootLayer().Save()
        from features.usd_assembler.component_auto import add_proposed, exists

        publish_file(src, self.project, "test", "adam", "proj")
        if not exists(self.project, "utah"):
            add_proposed(self.project, "utah", ["geo"])  # created by hand (ADR 0023)
        return flat_version_path(layout.variant_dir(self.project, _TOKENS), _BASE, 1, ".usda")

    def _faces(self, stage: Usd.Stage, path: str) -> int:
        counts = UsdGeom.Mesh(stage.GetPrimAtPath(path)).GetFaceVertexCountsAttr().Get()
        return len(counts or [])

    def test_proxy_is_written_beside_the_version_and_used_by_the_asset(self) -> None:
        with mock.patch.dict(os.environ, {"FLUX_PROXY_USD": "1", "FLUX_PROXY_REDUCTION": "0.9"}):
            version = self._publish_geo()
        self.assertTrue(version.is_file())
        self.assertTrue(proxy_sibling(version).is_file())        # not on LAST, on the version

        stage = Usd.Stage.Open(str(component_last(self.project, "utah")))
        render, proxy = "/utah/geo/render/body", "/utah/geo/proxy/body"
        self.assertEqual(str(UsdGeom.Imageable(stage.GetPrimAtPath(render)).GetPurposeAttr().Get()), "render")
        self.assertEqual(str(UsdGeom.Imageable(stage.GetPrimAtPath(proxy)).GetPurposeAttr().Get()), "proxy")
        self.assertLess(self._faces(stage, proxy), self._faces(stage, render))

    def test_without_the_flag_the_asset_references_the_publish_itself(self) -> None:
        with mock.patch.dict(os.environ, {"FLUX_PROXY_USD": "0"}):
            version = self._publish_geo()
        self.assertTrue(version.is_file())
        self.assertFalse(proxy_sibling(version).exists())
        stage = Usd.Stage.Open(str(component_last(self.project, "utah")))
        self.assertTrue(stage.GetPrimAtPath("/utah/geo/render/body").IsValid())
        self.assertFalse(stage.GetPrimAtPath("/utah/geo/proxy/body").IsValid())


if __name__ == "__main__":
    unittest.main()
