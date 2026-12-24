# USD_ASSEMBLER_V2 A2: library of existing components (created by hand, ADR 0023, product
# usd/component of an asset, ADR 0097) and assemblies, with state, used_by, instance ->
# component mapping and broken links.

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from core import tokens_store as tok
from features.usd_assembler import component_auto as ca
from features.usd_assembler import assembly_v2 as av
from features.usd_assembler.library import _tokens_of, asset_usd, build_library, token_keys
from features.usd_export import LightAsset, MeshData, SkeletonData, publish_light_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
_TASKS = {"geo": "modeling", "rig": "rigging"}


def _asset() -> LightAsset:
    return LightAsset(
        asset="tmp",
        skeleton=SkeletonData(joints=["Root"], bind_transforms=[_ID], rest_transforms=[_ID]),
        meshes=[MeshData(name="body", points=[(0, 0, 0), (1, 0, 0), (1, 1, 0)],
                         face_vertex_counts=[3], face_vertex_indices=[0, 1, 2])],
    )


def _new_project(root: Path, names: dict[str, str]) -> Path:
    project = root / "proj"
    project.mkdir()
    tokens = naming_tokens.build_default_tokens()
    tokens["name"].update(names)
    tok.save_tokens(project, tokens)
    return project


def _publish(project: Path, type_: str, name: str, step: str = "geo") -> dict:
    toks = {"project": "proj", "type": type_, "name": name, "step": step, "task": _TASKS[step],
            "variant": "main"}
    return publish_light_asset(_asset(), project, fmt="usd", dest_dir=layout.variant_dir(project, toks),
                               base_name=f"proj_{type_}_{name}_{step}_{_TASKS[step]}_main")


class Library(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = _new_project(Path(self._tmp.name), {"utah": "char", "empty": "char", "forest": "set"})
        _publish(self.project, "char", "utah")
        ca.add_proposed(self.project, "utah", ["geo", "rig"])     # v001 created, v002 filled

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_component_listed_ok(self) -> None:
        lib = build_library(self.project)
        self.assertEqual([c["name"] for c in lib["components"]], ["utah"])
        comp = lib["components"][0]
        self.assertEqual((comp["state"], comp["version"], comp["steps"]), ("ok", "v002", ["geo", "rig"]))
        self.assertEqual([(f["step"], f["resolved_version"], f["composed_version"]) for f in comp["files"]],
                         [("geo", "v001", "v001")])
        self.assertEqual((comp["type"], comp["tokens"]), ("char", {"type": "char"}))  # deep link to Production
        self.assertTrue(comp["live"].endswith("proj_char_utah_component_live.usda"))
        # a set is a decor (assembly): never a component to create
        self.assertEqual(lib["creatable"], ["empty"])
        self.assertIn("geo", lib["steps"])
        self.assertNotIn("mult", lib["steps"])
        self.assertEqual(lib["rules"]["block_of_step"]["geo"], "model")

    def test_published_asset_without_component_is_not_listed(self) -> None:
        _publish(self.project, "char", "empty")
        lib = build_library(self.project)
        self.assertEqual([c["name"] for c in lib["components"]], ["utah"])
        self.assertEqual(lib["creatable"], ["empty"])

    def test_missing_component_folder(self) -> None:
        shutil.rmtree(self.project / "assets" / "char" / "utah" / "usd")
        lib = build_library(self.project)
        self.assertEqual(lib["components"], [])
        self.assertEqual(lib["creatable"], ["empty", "utah"])

    def test_frozen_file_survives_publish_and_proposals_are_listed(self) -> None:
        _publish(self.project, "char", "utah", "rig")
        comp = build_library(self.project)["components"][0]
        self.assertEqual([p["base"] for p in comp["proposed"]], ["proj_char_utah_rig_rigging_main"])
        recipe = ca.current_recipe(self.project, "utah")
        recipe["files"][0]["version"] = "v001"
        ca.save_component(self.project, "utah", recipe)
        _publish(self.project, "char", "utah")      # geo v002
        comp = build_library(self.project)["components"][0]
        self.assertEqual((comp["files"][0]["composed_version"], comp["state"]), ("v001", "ok"))

    def test_new_publish_makes_a_frozen_free_component_stale_only_until_refresh(self) -> None:
        recipe = ca.current_recipe(self.project, "utah")
        self.assertEqual(recipe["files"][0]["version"], "latest")
        _publish(self.project, "char", "utah")      # geo v002: the publish hook re-composes
        comp = build_library(self.project)["components"][0]
        self.assertEqual((comp["version"], comp["files"][0]["composed_version"], comp["state"]),
                         ("v003", "v002", "ok"))

    def test_removed_file_leaves_the_component(self) -> None:
        recipe = ca.current_recipe(self.project, "utah")
        recipe["files"] = []
        res = ca.save_component(self.project, "utah", recipe)
        self.assertEqual(res["files"], {})
        comp = build_library(self.project)["components"][0]
        self.assertEqual((comp["state"], [p["base"] for p in comp["proposed"]]),
                         ("empty", ["proj_char_utah_geo_modeling_main"]))

    # ── assemblies (a decor = asset of type set, product usd/assembly) ──────
    def test_assembly_instances_and_used_by(self) -> None:
        av.create_assembly(self.project, "forest")
        av.edit_assembly(self.project, "forest", [{"op": "add", "component": "utah", "count": 2},
                                                  {"op": "set_version", "name": "utah_02", "version": "v001"}])
        lib = build_library(self.project)
        self.assertEqual(len(lib["assemblies"]), 1)
        asm = lib["assemblies"][0]
        self.assertEqual((asm["name"], asm["type"], asm["version"], asm["versions"]),
                         ("forest", "set", "v002", ["v001", "v002"]))
        self.assertTrue(asm["file"].endswith("assets/set/forest/usd/assembly/live/proj_set_forest_assembly_live.usda".replace("/", os.sep)))
        self.assertEqual([i["component"] for i in asm["instances"]], ["utah", "utah"])
        self.assertEqual([i["follows_live"] for i in asm["instances"]], [True, False])
        self.assertFalse(any(i["broken"] for i in asm["instances"]))
        self.assertEqual((asm["layout"], asm["layout_version"]), (None, None))
        self.assertEqual(lib["components"][0]["used_by"], ["forest"])
        self.assertNotIn("forest", lib["creatable"])          # a decor is never a component

    def test_asset_usd_of_a_decor_and_of_a_component(self) -> None:
        av.create_assembly(self.project, "forest")
        av.edit_assembly(self.project, "forest", [{"op": "add", "component": "utah"}])
        res = asset_usd(self.project, "forest")
        self.assertEqual((res["type"], res["component"], res["assembly"]["name"]), ("set", None, "forest"))
        res = asset_usd(self.project, "utah")
        self.assertEqual((res["component"]["name"], res["assembly"], res["used_by"]), ("utah", None, ["forest"]))


class TokenSorting(unittest.TestCase):
    """Retake 03: components and assemblies carry their classification tokens (from
    tokens.json, never from a prim name / vNNN / live) for sorting and filtering. Since
    ADR 0097 tokens hold no folder: the type is the one category."""

    def test_tokens_of_cases(self) -> None:
        tokens = naming_tokens.build_default_tokens()
        tokens["name"].update({"utah": "char", "rock": "props"})
        self.assertEqual(_tokens_of(tokens, "utah"), {"type": "char"})
        self.assertEqual(_tokens_of(tokens, "rock"), {"type": "props"})
        self.assertEqual(_tokens_of(tokens, "nope"), {})

    def test_token_keys_type_first(self) -> None:
        entries = [{"tokens": {"biome": "desert", "type": "props"}}, {"tokens": {}}, {}]
        self.assertEqual(token_keys(entries), ["type", "biome"])
        self.assertEqual(token_keys([]), [])

    def test_library_components_carry_their_type(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = _new_project(Path(tmp.name), {"utah": "char", "rock": "props"})
        for name, type_ in (("utah", "char"), ("rock", "props")):
            _publish(project, type_, name)
            ca.add_proposed(project, name, ["geo"])
        lib = build_library(project)
        self.assertEqual({c["name"]: c["tokens"] for c in lib["components"]},
                         {"utah": {"type": "char"}, "rock": {"type": "props"}})
        self.assertEqual(lib["token_keys"], ["type"])


if __name__ == "__main__":
    unittest.main()
