# USD_ASSEMBLER_V2 A3: versioned assemblies edited from the Library (decisions section 10).
# A decor is an asset of type set, its USD the product usd/assembly (ADR 0097 point 3).

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from pxr import Sdf, Usd, UsdGeom

from core import tokens_store as tok
from features.usd_assembler import assembly_v2 as av
from features.usd_assembler.library import build_library
from flux_naming import tokens as naming_tokens
from tests.usd_assembler._assets import component_of, model_text, publish_asset

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
_BASE = "proj_set_town_assembly"


def new_project(root: Path) -> Path:
    project = root / "proj"
    project.mkdir()
    tokens = naming_tokens.build_default_tokens()
    tokens["name"].update({"utah": "char", "barrel": "props"})
    tok.save_tokens(project, tokens)
    publish_asset(project, "utah", "geo", model_text("utah", variant_set="outfit"))
    publish_asset(project, "barrel", "geo", model_text("barrel"))
    return project


class AssemblyV2(unittest.TestCase):
    def setUp(self) -> None:
        # deterministic: the proxy hook is an opt-in of the project, not of these tests
        env = mock.patch.dict(os.environ, {"FLUX_PROXY_USD": "0"})
        env.start()
        self.addCleanup(env.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.project = new_project(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _stage(self, name: str = "town") -> Usd.Stage:
        return Usd.Stage.Open(str(av.assembly_dir(self.project, name) / "live" / f"proj_set_{name}_assembly_live.usda"))

    def test_create_add_and_compose(self) -> None:
        self.assertEqual(av.create_assembly(self.project, "town")["version"], "v001")
        res = av.edit_assembly(self.project, "town", [
            {"op": "add", "component": "utah", "count": 2},
            {"op": "add", "component": "barrel"},
        ])
        self.assertEqual(res["version"], "v002")
        self.assertEqual(res["entry"], av.assembly_dir(self.project, "town") / "v002" / f"{_BASE}_v002.usda")
        names = [(i["type"], i["name"]) for i in av.read_instances(self.project, "town")]
        self.assertEqual(names, [("char", "utah_01"), ("char", "utah_02"), ("props", "barrel_01")])

        stage = self._stage()
        root = stage.GetDefaultPrim()
        self.assertEqual(root.GetPath().pathString, "/town")
        self.assertEqual(Usd.ModelAPI(root).GetKind(), "assembly")
        self.assertEqual(Usd.ModelAPI(stage.GetPrimAtPath("/town/char")).GetKind(), "group")
        inst = stage.GetPrimAtPath("/town/char/utah_01")
        self.assertTrue(inst.IsInstance())
        self.assertEqual(Usd.ModelAPI(inst).GetKind(), "component")
        comp_live = component_of(self.project, "utah")
        comp_stage = Usd.Stage.Open(str(comp_live))
        self.assertEqual(inst.GetTypeName(), comp_stage.GetDefaultPrim().GetTypeName())   # SkelRoot kept
        meshes = [p for p in Usd.PrimRange(inst, Usd.TraverseInstanceProxies()) if p.IsA(UsdGeom.Mesh)]
        self.assertEqual(len(meshes), 1)

        entry = av.current_entry(self.project, "town")
        contents = Sdf.Layer.FindOrOpen(str(entry.parent / f"{_BASE}_contents.usda"))
        ref = contents.GetPrimAtPath("/town/char/utah_01").referenceList.prependedItems[0]
        # from assets/set/town/usd/assembly/v002/ up to assets/, then down to the component
        self.assertEqual(ref.assetPath,
                         "../../../../../char/utah/usd/component/main/proj_char_utah_component_main.usda")

        lib = build_library(self.project)
        town = next(a for a in lib["assemblies"] if a["name"] == "town")
        self.assertEqual((town["version"], town["versions"]), ("v002", ["v001", "v002"]))
        self.assertEqual(len(town["instances"]), 3)
        utah = next(c for c in lib["components"] if c["name"] == "utah")
        self.assertEqual(utah["used_by"], ["town"])

    def test_asset_not_assembled_yet_does_not_stop_the_edit_of_the_others(self) -> None:
        av.create_assembly(self.project, "town")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "utah"}, {"op": "add", "component": "barrel"}])
        component = component_of(self.project, "barrel")
        content = component.read_bytes()
        component.unlink()

        res = av.edit_assembly(self.project, "town", [{"op": "duplicate", "name": "utah_01"}])
        self.assertTrue(any("barrel_01" in w for w in res["warnings"]), res["warnings"])
        self.assertEqual(len(av.read_instances(self.project, "town")), 3)
        with self.assertRaises(ValueError):
            av.edit_assembly(self.project, "town", [{"op": "add", "component": "barrel"}])

        component.write_bytes(content)      # assembled at last: the decor shows it by itself
        stage = self._stage()
        self.assertTrue(stage.GetPrimAtPath("/town/props/barrel_01").IsInstance())

    def test_duplicate_rename_remove_relink(self) -> None:
        av.create_assembly(self.project, "town")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "utah"}])
        res = av.edit_assembly(self.project, "town", [
            {"op": "duplicate", "name": "utah_01"},
            {"op": "rename", "name": "utah_02", "new_name": "hero"},
            {"op": "relink", "name": "hero", "component": "barrel"},
        ])
        self.assertTrue(any("hero" in w for w in res["warnings"]))
        insts = av.read_instances(self.project, "town")
        self.assertEqual([(i["name"], i["type"], i["component"]) for i in insts],
                         [("utah_01", "char", "utah"), ("hero", "props", "barrel")])
        av.edit_assembly(self.project, "town", [{"op": "remove", "name": "hero"}])
        self.assertEqual([i["name"] for i in av.read_instances(self.project, "town")], ["utah_01"])

    def test_instance_picks_a_component_choice(self) -> None:
        # Each instance can pick another choice of the menus of its asset.
        av.create_assembly(self.project, "town")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "utah", "count": 2}])
        res = av.edit_assembly(self.project, "town", [
            {"op": "set_choice", "name": "utah_02", "set": "outfit", "choice": "b"}])
        self.assertEqual(res["warnings"], [])
        stage = self._stage()
        self.assertEqual(stage.GetPrimAtPath("/town/char/utah_01").GetVariantSet("outfit").GetVariantSelection(), "a")
        self.assertEqual(stage.GetPrimAtPath("/town/char/utah_02").GetVariantSet("outfit").GetVariantSelection(), "b")
        inst = next(i for i in av.read_instances(self.project, "town") if i["name"] == "utah_02")
        self.assertEqual(inst["choices"], {"outfit": "b"})
        # back to the component default, and an unknown choice is refused
        av.edit_assembly(self.project, "town", [
            {"op": "set_choice", "name": "utah_02", "set": "outfit", "choice": ""}])
        self.assertEqual(av.read_instances(self.project, "town")[1].get("choices", {}), {})
        with self.assertRaises(ValueError):
            av.edit_assembly(self.project, "town", [
                {"op": "set_choice", "name": "utah_01", "set": "outfit", "choice": "nope"}])

    def test_noop_edit_and_errors(self) -> None:
        av.create_assembly(self.project, "town")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "utah"}])
        res = av.edit_assembly(self.project, "town", [{"op": "set_choice", "name": "utah_01", "set": "outfit", "choice": ""}])
        self.assertTrue(res["unchanged"])
        for ops in ([{"op": "add", "component": "ghost"}],
                    [{"op": "remove", "name": "nope"}]):
            with self.assertRaises(ValueError):
                av.edit_assembly(self.project, "town", ops)
        with self.assertRaises(ValueError):
            av.create_assembly(self.project, "town")
        for bad in ("bad name", "Town", "town_b"):     # name token: lowercase, no '_'
            with self.assertRaises(ValueError):
                av.create_assembly(self.project, bad)
        with self.assertRaises(ValueError):
            av.edit_assembly(self.project, "nowhere", [])

    def test_duplicate_assembly(self) -> None:
        av.create_assembly(self.project, "town")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "barrel", "count": 3}])
        self.assertEqual(av.create_assembly(self.project, "village", source="town")["version"], "v001")
        self.assertEqual(len(av.read_instances(self.project, "village")), 3)

    def test_a_decor_is_an_asset_of_type_set(self) -> None:
        tokens = tok.load_tokens(self.project)
        tokens["type"].remove("set")
        tok.save_tokens(self.project, tokens)
        av.create_assembly(self.project, "town")
        tokens = tok.load_tokens(self.project)
        self.assertIn("set", tokens["type"])
        self.assertEqual(tokens["name"]["town"], "set")
        self.assertEqual(av.assembly_dir(self.project, "town"),
                         self.project / "assets" / "set" / "town" / "usd" / "assembly")
        self.assertTrue((av.assembly_dir(self.project, "town") / "live" / f"{_BASE}_live.usda").is_file())

        av.edit_assembly(self.project, "town", [{"op": "add", "component": "utah"}])
        lib = build_library(self.project)
        self.assertIn("town", [a["name"] for a in lib["assemblies"]])
        self.assertNotIn("town", [c["name"] for c in lib["components"]])   # not a component
        town = next(a for a in lib["assemblies"] if a["name"] == "town")
        self.assertEqual(town["broken"], 0)
        stage = Usd.Stage.Open(town["file"])          # keep the stage alive while reading it
        self.assertTrue(stage.GetPrimAtPath("/town/char/utah_01").IsValid())

    def test_an_asset_of_another_type_cannot_become_a_decor(self) -> None:
        with self.assertRaises(ValueError):
            av.create_assembly(self.project, "utah")      # utah is a char

    def test_layout_is_sublayered_and_orphans_warned(self) -> None:
        av.create_assembly(self.project, "town")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "utah"}])
        from features.usd_assembler.layout_publish import publish_layout

        publish_layout(self.project, "town", {"utah_01": list(_ID)})              # layout v001, assembly v003
        res = av.edit_assembly(self.project, "town", [{"op": "rename", "name": "utah_01", "new_name": "hero"}])
        self.assertEqual(res["version"], "v004")
        self.assertTrue(any("orphelin" in w and "/town/char/utah_01" in w for w in res["warnings"]))
        payload = Sdf.Layer.FindOrOpen(str(res["folder"] / f"{_BASE}_payload.usda"))
        self.assertEqual(list(payload.subLayerPaths),
                         ["../../layout/v001/proj_set_town_layout_v001.usda", f"./{_BASE}_contents.usda"])


if __name__ == "__main__":
    unittest.main()
