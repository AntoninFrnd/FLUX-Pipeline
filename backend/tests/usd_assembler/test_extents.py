# extentsHint on product entries (USD strategy R2): a component / assembly shows a
# correct bound while its payload is unloaded.

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pxr import Sdf, Usd, UsdGeom

from core import tokens_store as tok
from features.usd_assembler import assembly_v2 as av
from features.usd_assembler.component_auto import add_proposed, component_live
from features.usd_assembler.extents import compute_extents_hint
from features.usd_export import LightAsset, MeshData, SkeletonData, publish_light_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)


def _asset() -> LightAsset:
    return LightAsset(
        asset="tmp",
        skeleton=SkeletonData(joints=["Root"], bind_transforms=[_ID], rest_transforms=[_ID]),
        meshes=[MeshData(name="body", points=[(0, 0, 0), (2, 0, 0), (2, 3, 0)],
                         face_vertex_counts=[3], face_vertex_indices=[0, 1, 2])],
    )


def _hint(entry: Path):
    layer = Sdf.Layer.FindOrOpen(str(entry))
    spec = layer.GetPrimAtPath(layer.defaultPrim)
    attr = spec.attributes.get("extentsHint")
    return None if attr is None else attr.default


class ExtentsHint(unittest.TestCase):
    def setUp(self) -> None:
        env = mock.patch.dict(os.environ, {"FLUX_PROXY_USD": "0"})
        env.start()
        self.addCleanup(env.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["name"]["utah"] = "char"
        tok.save_tokens(self.project, tokens)
        toks = {"project": "proj", "type": "char", "name": "utah", "step": "geo", "task": "modeling",
                "variant": "main"}
        publish_light_asset(_asset(), self.project, fmt="usda", dest_dir=layout.variant_dir(self.project, toks),
                            base_name="proj_char_utah_geo_modeling_main")
        add_proposed(self.project, "utah", ["geo"])
        self.component = component_live(self.project, "utah")

    def _entry(self, live: Path) -> Path:
        layer = Sdf.Layer.FindOrOpen(str(live))
        return (live.parent / layer.subLayerPaths[0]).resolve()

    def test_component_entry_carries_the_geometry_bound(self) -> None:
        hint = _hint(self._entry(self.component))
        self.assertIsNotNone(hint)
        # default purpose: the mesh spans (0,0,0) .. (2,3,0)
        self.assertEqual(tuple(hint[0]), (0.0, 0.0, 0.0))
        self.assertEqual(tuple(hint[1]), (2.0, 3.0, 0.0))

    def test_unloaded_component_uses_the_hint(self) -> None:
        stage = Usd.Stage.Open(str(self.component), Usd.Stage.LoadNone)
        cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_], useExtentsHint=True)
        rng = cache.ComputeWorldBound(stage.GetDefaultPrim()).ComputeAlignedRange()
        self.assertEqual(tuple(rng.GetMax()), (2.0, 3.0, 0.0))

    def test_assembly_bound_comes_from_component_hints(self) -> None:
        av.create_assembly(self.project, "town")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "utah"}])
        live = av.assembly_dir(self.project, "town") / "live" / "proj_set_town_assembly_live.usda"
        hint = _hint(self._entry(live))
        self.assertIsNotNone(hint)
        self.assertEqual(tuple(hint[1]), (2.0, 3.0, 0.0))

    def test_empty_or_missing_layer_gives_no_hint(self) -> None:
        self.assertIsNone(compute_extents_hint(self.project / "nope.usda"))
        empty = self.project / "empty.usda"
        layer = Sdf.Layer.CreateNew(str(empty))
        Sdf.PrimSpec(layer, "X", Sdf.SpecifierDef, "Xform")
        layer.defaultPrim = "X"
        layer.Save()
        self.assertIsNone(compute_extents_hint(empty))


if __name__ == "__main__":
    unittest.main()
