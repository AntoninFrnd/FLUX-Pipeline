# Read-only composition of a published USD entry (USD page "Composition" view).

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from core import tokens_store as tok
from features.usd_assembler import assembly_v2 as av
from features.usd_assembler.component_auto import add_proposed, component_live
from features.usd_assembler.inspect import composition
from features.usd_export import LightAsset, MeshData, SkeletonData, publish_light_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)


def _asset() -> LightAsset:
    return LightAsset(
        asset="tmp",
        skeleton=SkeletonData(joints=["Root"], bind_transforms=[_ID], rest_transforms=[_ID]),
        meshes=[MeshData(name="body", points=[(0, 0, 0), (1, 0, 0), (1, 1, 0)],
                         face_vertex_counts=[3], face_vertex_indices=[0, 1, 2])],
    )


class Composition(unittest.TestCase):
    def setUp(self) -> None:
        # deterministic: the proxy hook is an opt-in of the project, not of these tests
        env = mock.patch.dict(os.environ, {"FLUX_PROXY_USD": "0"})
        env.start()
        self.addCleanup(env.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["name"]["utah"] = "char"
        tok.save_tokens(self.project, tokens)
        for variant in ("main", "b"):
            toks = {"project": "proj", "type": "char", "name": "utah", "step": "geo", "task": "modeling",
                    "variant": variant}
            publish_light_asset(_asset(), self.project, fmt="usda",
                                dest_dir=layout.variant_dir(self.project, toks),
                                base_name=f"proj_char_utah_geo_modeling_{variant}")
        add_proposed(self.project, "utah", ["geo"])      # created by hand (ADR 0023)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_component_tree_layers_and_variants(self) -> None:
        comp = composition(component_live(self.project, "utah"))
        self.assertEqual(comp["default_prim"], "utah")
        tree = comp["tree"]
        # GEO only, no skin: the root stays an Xform, RIG makes it a SkelRoot (ADR 0034).
        self.assertEqual((tree["path"], tree["kind"], tree["type"]), ("/utah", "component", "Xform"))
        self.assertEqual(tree["arcs"][0]["arc"], "payload")
        self.assertEqual(sorted(tree["variant_sets"]), ["geo_b", "geo_main"])      # one per file
        self.assertEqual(sorted(tree["variant_sets"]["geo_b"]["variants"]), ["off", "on"])
        self.assertEqual(tree["variant_sets"]["geo_b"]["selection"], "on")
        names = [c["name"] for c in tree["children"]]
        self.assertIn("geo", names)
        geo = next(c for c in tree["children"] if c["name"] == "geo")
        self.assertEqual([c["name"] for c in geo["children"]], ["render"])
        self.assertTrue(comp["layers"][0]["root"])
        self.assertTrue(any(entry["path"].endswith("proj_char_utah_component_model.usda") for entry in comp["layers"]))

    def test_assembly_stops_at_instances(self) -> None:
        av.create_assembly(self.project, "town")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "utah"}])
        comp = composition(av.assembly_dir(self.project, "town") / "live" / "proj_set_town_assembly_live.usda")
        town = comp["tree"]
        self.assertEqual(town["kind"], "assembly")
        inst = town["children"][0]["children"][0]
        self.assertEqual((inst["name"], inst["kind"], inst["instanceable"]), ("utah_01", "component", True))
        self.assertEqual(inst["children"], [])          # an instance is not traversed
        self.assertTrue(inst["truncated"])
        self.assertEqual(inst["arcs"][0]["arc"], "reference")
        # R4: the instanced component's payload is not loaded, its geometry is never read.
        self.assertFalse(any(entry["path"].endswith("proj_char_utah_component_model.usda") for entry in comp["layers"]))

    def test_missing_file(self) -> None:
        with self.assertRaises(ValueError):
            composition(self.project / "nope.usda")


if __name__ == "__main__":
    unittest.main()
