# USD_ASSEMBLER_V2 A2: library of the assembled assets and of the decors, with state, used_by,
# instance -> asset mapping and broken links.

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from core import tokens_store as tok
from features.usd_assembler import assembly_v2 as av
from features.usd_assembler.library import _tokens_of, asset_usd, build_library, token_keys
from flux_naming import tokens as naming_tokens
from tests.usd_assembler._assets import model_text, publish_asset, rig_text


def _new_project(root: Path, names: dict[str, str]) -> Path:
    project = root / "proj"
    project.mkdir()
    tokens = naming_tokens.build_default_tokens()
    tokens["name"].update(names)
    tok.save_tokens(project, tokens)
    return project


class Library(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = _new_project(Path(self._tmp.name), {"utah": "char", "empty": "char", "forest": "set"})
        publish_asset(self.project, "utah", "geo", model_text("utah"))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_component_listed_ok(self) -> None:
        lib = build_library(self.project)
        self.assertEqual([c["name"] for c in lib["components"]], ["utah"])
        comp = lib["components"][0]
        self.assertEqual((comp["state"], comp["waiting"]), ("ok", []))
        self.assertEqual(comp["departments"], [{"department": "geometry", "version": "v001"}])
        self.assertEqual((comp["type"], comp["tokens"]), ("char", {"type": "char"}))  # deep link to Production
        self.assertTrue(comp["live"].endswith("proj_char_utah_component_main.usda"))

    def test_missing_component_folder(self) -> None:
        shutil.rmtree(self.project / "assets" / "char" / "utah" / "usd")
        self.assertEqual(build_library(self.project)["components"], [])

    def test_asset_that_waits_says_what_it_holds_and_why(self) -> None:
        publish_asset(self.project, "utah", "rig", rig_text("utah"))
        publish_asset(self.project, "utah", "geo", model_text("utah", ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))))
        comp = build_library(self.project)["components"][0]
        self.assertEqual(comp["state"], "waiting")
        self.assertEqual([d["version"] for d in comp["departments"]], ["v001", "v001"])
        self.assertTrue(comp["waiting"][0].startswith("skinPoints"), comp["waiting"])

    # ── assemblies (a decor = asset of type set, product usd/assembly) ──────
    def test_assembly_instances_and_used_by(self) -> None:
        av.create_assembly(self.project, "forest")
        av.edit_assembly(self.project, "forest", [{"op": "add", "component": "utah", "count": 2}])
        lib = build_library(self.project)
        self.assertEqual(len(lib["assemblies"]), 1)
        asm = lib["assemblies"][0]
        self.assertEqual((asm["name"], asm["type"], asm["version"], asm["versions"]),
                         ("forest", "set", "v002", ["v001", "v002"]))
        self.assertTrue(asm["file"].endswith("assets/set/forest/usd/assembly/live/proj_set_forest_assembly_live.usda".replace("/", os.sep)))
        self.assertEqual([i["component"] for i in asm["instances"]], ["utah", "utah"])
        self.assertFalse(any(i["broken"] for i in asm["instances"]))
        self.assertEqual((asm["layout"], asm["layout_version"]), (None, None))
        self.assertEqual(lib["components"][0]["used_by"], ["forest"])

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
        for name in ("utah", "rock"):
            publish_asset(project, name, "geo", model_text(name))
        lib = build_library(project)
        self.assertEqual({c["name"]: c["tokens"] for c in lib["components"]},
                         {"utah": {"type": "char"}, "rock": {"type": "props"}})
        self.assertEqual(lib["token_keys"], ["type"])


if __name__ == "__main__":
    unittest.main()
