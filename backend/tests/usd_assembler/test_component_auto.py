# ADR 0023 (+ 0018 location, 0019 department layers, 0097 product layout): a component is
# created by hand from the project's asset steps; files (any number per step, any format)
# are toggled by one variantSet each; targets drive shaders / animations; a publish only
# updates a component that exists.

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from pxr import Sdf, Usd, UsdGeom, UsdSkel

from core import tokens_store as tok
from features.usd_assembler import component_auto as ca
from features.usd_export import AnimData, LightAsset, MeshData, SkeletonData, publish_light_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
_NAME = "utah"
_ROOT_REL = "assets/char/utah"
_BASE = "proj_char_utah_component"
_TASKS = {"geo": "modeling", "rig": "rigging", "anim": "animation", "shading": "lookdev", "groom": "grooming"}


def _asset(joints: list[str], mesh: str = "body", anim: AnimData | None = None) -> LightAsset:
    n = len(joints)
    return LightAsset(
        asset="tmp",
        skeleton=SkeletonData(joints=joints, bind_transforms=[_ID] * n, rest_transforms=[_ID] * n),
        meshes=[MeshData(name=mesh, points=[(0, 0, 0), (1, 0, 0), (1, 1, 0)],
                         face_vertex_counts=[3], face_vertex_indices=[0, 1, 2])],
        anim=anim,
    )


def _anim(joint: str = "Root/Hip") -> AnimData:
    # A clip is motion only (2026-09-18): the joint has to move.
    return AnimData(joints=[joint], times=[1.0, 2.0], translations=[[(0, 0, 0)], [(1, 0, 0)]],
                    rotations=[[(0, 0, 0, 1)]] * 2, scales=[[(1, 1, 1)]] * 2, fps=24.0)


class ManualComponent(unittest.TestCase):
    def setUp(self) -> None:
        # deterministic: the proxy hook is an opt-in of the project, not of these tests
        env = mock.patch.dict(os.environ, {"FLUX_PROXY_USD": "0"})
        env.start()
        self.addCleanup(env.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["name"][_NAME] = "char"
        tok.save_tokens(self.project, tokens)
        self.usd_dir = self.project / _ROOT_REL / "usd" / "component"

    # ── helpers ────────────────────────────────────────────────────────────
    def _publish(self, step: str, joints: list[str], variant: str = "main",
                 mesh: str = "body", anim: AnimData | None = None, fmt: str = "usd") -> dict:
        toks = {"project": "proj", "type": "char", "name": _NAME, "step": step,
                "task": _TASKS[step], "variant": variant}
        return publish_light_asset(_asset(joints, mesh, anim), self.project, fmt=fmt,
                                   dest_dir=layout.variant_dir(self.project, toks),
                                   base_name=f"proj_char_{_NAME}_{step}_{_TASKS[step]}_{variant}", user="adam")

    def _add_publishes(self, recipe: dict, **overrides) -> dict:
        for p in ca.proposed_files(self.project, _NAME, recipe, ca.available_steps(self.project)):
            fid = f"{p['step']}_{p['variant']}"
            recipe["files"].append({"id": fid, "step": p["step"], "source": "publish",
                                    "base": p["base"], "task": p["task"], "variant": p["variant"],
                                    "format": p["format"], **overrides.get(fid, {})})
        return recipe

    def _stage(self) -> Usd.Stage:
        return Usd.Stage.Open(str(self.usd_dir / "live" / f"{_BASE}_live.usda"))

    def _manual(self, rel: str, prim: str = "/X") -> str:
        path = self.project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        stage = Usd.Stage.CreateNew(str(path))
        UsdGeom.Mesh.Define(stage, prim)
        stage.SetDefaultPrim(stage.GetPrimAtPath(prim.split("/")[1] and "/" + prim.split("/")[1]))
        stage.GetRootLayer().Save()
        return rel

    # ── creation ───────────────────────────────────────────────────────────
    def test_publish_never_creates_a_component(self) -> None:
        res = self._publish("geo", ["Root"])
        self.assertIsNone(res["component"])
        self.assertFalse(self.usd_dir.exists() and any(self.usd_dir.iterdir()))

    def test_component_is_a_product_of_the_asset(self) -> None:
        res = ca.create_component(self.project, _NAME, ["geo"])
        self.assertEqual(res["entry"], self.usd_dir / "v001" / f"{_BASE}_v001.usda")
        self.assertEqual(ca.component_live(self.project, _NAME), self.usd_dir / "live" / f"{_BASE}_live.usda")
        stage = self._stage()
        root = stage.GetPrimAtPath("/utah")
        self.assertEqual(Usd.ModelAPI(root).GetKind(), "component")
        self.assertEqual(Usd.ModelAPI(root).GetAssetName(), _NAME)

    def test_manual_creation_with_existing_steps_only(self) -> None:
        res = ca.create_component(self.project, _NAME, ["geo", "shading"])
        self.assertEqual(res["version"], "v001")
        recipe = ca.current_recipe(self.project, _NAME)
        self.assertEqual((recipe["steps"], recipe["files"]), (["geo", "shading"], []))
        self.assertEqual([b["name"] for b in recipe["blocks"]], ["model", "look", "rig"])     # ADR 0024
        with self.assertRaisesRegex(ValueError, "existe deja"):
            ca.create_component(self.project, _NAME, ["geo"])

    def test_unknown_or_duplicate_step_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "inexistant"):
            ca.create_component(self.project, _NAME, ["geo", "nope"])
        with self.assertRaisesRegex(ValueError, "double"):
            ca.create_component(self.project, _NAME, ["geo", "geo"])
        with self.assertRaisesRegex(ValueError, "inexistant"):
            ca.create_component(self.project, _NAME, ["mult"])
        self.assertFalse(ca.exists(self.project, _NAME))

    def test_unknown_asset_and_set_are_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "asset inconnu"):
            ca.create_component(self.project, "nobody", ["geo"])
        tokens = tok.load_tokens(self.project)
        tokens["name"]["town"] = "set"
        tok.save_tokens(self.project, tokens)
        with self.assertRaisesRegex(ValueError, "decor"):
            ca.create_component(self.project, "town", ["geo"])

    def test_publish_updates_a_created_component(self) -> None:
        self._publish("geo", ["Root"])
        ca.create_component(self.project, _NAME, ["geo"])
        recipe = self._add_publishes(ca.current_recipe(self.project, _NAME))
        self.assertEqual(ca.save_component(self.project, _NAME, recipe)["version"], "v002")
        res = self._publish("geo", ["Root"])          # new geo version
        self.assertEqual(res["component"], "v003")
        files = ca.entry_signature(self.usd_dir / "v003" / f"{_BASE}_v003.usda")
        self.assertEqual(files["geo_main"]["version"], "v002")
        # A publish of a step the component does not use changes nothing.
        self.assertIsNone(self._publish("rig", ["Root"])["component"])

    def test_unreadable_latest_version_is_skipped(self) -> None:
        """2026-09-26: the v017 entry unreadable (OneDrive), live on v016: the component
        page showed the pxr error and no link at all."""
        from features.usd_assembler.library import list_components

        self._publish("geo", ["Root"])
        ca.create_component(self.project, _NAME, ["geo"])
        recipe = self._add_publishes(ca.current_recipe(self.project, _NAME))
        ca.save_component(self.project, _NAME, recipe)                    # v002, live
        broken = self.usd_dir / "v003"
        broken.mkdir()
        (broken / f"{_BASE}_v003.usda").write_text("#usda 1.0\n(\n  customLayerData = {")
        self.assertEqual(ca.unreadable_versions(self.usd_dir, _BASE), ["v003"])
        got = ca.current_recipe(self.project, _NAME)
        self.assertEqual([f["id"] for f in got["files"]], ["geo_main"])
        info = next(c for c in list_components(self.project) if c["name"] == _NAME)
        self.assertEqual((info["version"], [f["id"] for f in info["files"]]), ("v002", ["geo_main"]))
        self.assertTrue(any("v003" in w and "illisible" in w for w in info["warnings"]))
        # Next write goes past the broken folder, never over it.
        self.assertEqual(self._publish("geo", ["Root"])["component"], "v004")

    def test_non_usd_publishes_are_proposed_as_files(self) -> None:
        """2026-09-26: geo published in .abc only, the model block offered nothing."""
        import json
        base = "proj_char_utah_geo_modeling_main"
        folder = self.project / _ROOT_REL / "geo" / "modeling" / "main"
        (folder / "v003").mkdir(parents=True)
        (folder / "live").mkdir()
        (folder / "v003" / f"{base}_v003.abc").write_bytes(b"abc")
        (folder / "live" / f"{base}_live.abc").write_bytes(b"abc")
        (folder / "live" / f"{base}_live.abc.flux.json").write_text(json.dumps({"version": "v003"}))
        ca.create_component(self.project, _NAME, ["geo"])
        recipe = ca.current_recipe(self.project, _NAME)
        got = ca.proposed_files(self.project, _NAME, recipe, ["geo"])
        self.assertEqual([(p["base"], p["format"], p["version"], p["path"]) for p in got],
                         [(base, "abc", "v003", f"{_ROOT_REL}/geo/modeling/main/live/{base}_live.abc")])
        # Linked as a file, it is not offered again; "Tout ajouter" leaves it to the artist.
        recipe["files"].append({"id": "geo_main_abc", "step": "geo", "source": "manual",
                                "path": got[0]["path"], "format": "abc"})
        self.assertEqual(ca.proposed_files(self.project, _NAME, recipe, ["geo"]), [])
        self.assertIsNone(ca.add_proposed(self.project, _NAME))

    def test_new_publish_is_proposed_not_added(self) -> None:
        self._publish("geo", ["Root"])
        ca.create_component(self.project, _NAME, ["geo"])
        ca.save_component(self.project, _NAME, self._add_publishes(ca.current_recipe(self.project, _NAME)))
        self._publish("geo", ["Root"], variant="b", mesh="hat")
        recipe = ca.current_recipe(self.project, _NAME)
        self.assertEqual([f["id"] for f in recipe["files"]], ["geo_main"])
        self.assertEqual([p["base"] for p in ca.proposed_files(self.project, _NAME, recipe)],
                         ["proj_char_utah_geo_modeling_b"])

    def test_add_proposed_creates_and_fills(self) -> None:
        self._publish("geo", ["Root"])
        res = ca.add_proposed(self.project, _NAME, ["geo"])
        self.assertEqual(res["version"], "v002")
        recipe = ca.current_recipe(self.project, _NAME)
        self.assertEqual([(f["id"], f["block"], f["task"], f["variant"]) for f in recipe["files"]],
                         [("geo_main", "model", "modeling", "main")])

    # ── files ──────────────────────────────────────────────────────────────
    def test_several_geometries_active_at_once_and_toggled_alone(self) -> None:
        self._publish("geo", ["Root"])
        self._publish("geo", ["Root"], variant="b", mesh="hat")
        ca.create_component(self.project, _NAME, ["geo"])
        ca.save_component(self.project, _NAME, self._add_publishes(ca.current_recipe(self.project, _NAME)))
        stage = self._stage()
        self.assertTrue(stage.GetPrimAtPath("/utah/geo/render/body").IsValid())
        self.assertTrue(stage.GetPrimAtPath("/utah/geo/render/hat").IsValid())
        stage.GetPrimAtPath("/utah").GetVariantSet("geo_b").SetVariantSelection("off")
        self.assertFalse(stage.GetPrimAtPath("/utah/geo/render/hat").IsValid())
        self.assertTrue(stage.GetPrimAtPath("/utah/geo/render/body").IsValid())

    def test_groom_without_default_prim_is_referenced_at_its_root(self) -> None:
        """2026-09-26: a Houdini groom file has no defaultPrim; the component
        referenced a prim named after the file (unresolved, empty groom)."""
        rel = f"{_ROOT_REL}/groom/grooming/wings/v001/proj_char_utah_groom_grooming_wings_v001.usda"
        path = self.project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        stage = Usd.Stage.CreateNew(str(path))
        UsdGeom.Xform.Define(stage, "/groom_procedural_WINGS")
        UsdGeom.BasisCurves.Define(stage, "/groom_procedural_WINGS/guides")
        stage.GetRootLayer().Save()
        ca.create_component(self.project, _NAME, ["groom"])
        recipe = ca.current_recipe(self.project, _NAME)
        recipe["files"].append({"id": "wings", "step": "groom", "source": "manual", "path": rel})
        ca.save_component(self.project, _NAME, recipe)
        self.assertEqual(ca.current_recipe(self.project, _NAME)["files"][0].get("kind"), "groom")
        comp = self._stage()
        guides = [p for p in comp.Traverse() if p.IsA(UsdGeom.BasisCurves)]
        self.assertEqual([str(p.GetPath()) for p in guides], ["/utah/groom/wings/guides"])

    def test_a_default_prim_that_does_not_exist_is_not_referenced(self) -> None:
        """A groom whose defaultPrim names a prim the file does not hold."""
        rel = f"{_ROOT_REL}/groom/grooming/tail/v001/proj_char_utah_groom_grooming_tail_v001.usda"
        path = self.project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        layer = Sdf.Layer.CreateNew(str(path))
        stage = Usd.Stage.Open(layer)
        UsdGeom.BasisCurves.Define(stage, "/groom_procedural_TAIL/guides")
        layer.defaultPrim = "proj_char_utah_groom_grooming_tail"
        layer.Save()
        from features.usd_assembler.resolve.flux_resolver import _default_prim
        self.assertEqual(_default_prim(path), "groom_procedural_TAIL")

    def test_texture_in_look_becomes_a_material_bound_on_its_targets(self) -> None:
        """2026-09-26: a .tx linked in the look block with the grooms as targets."""
        groom_rel = f"{_ROOT_REL}/groom/extra/wings_v001.usda"
        gp = self.project / groom_rel
        gp.parent.mkdir(parents=True, exist_ok=True)
        st = Usd.Stage.CreateNew(str(gp))
        UsdGeom.BasisCurves.Define(st, "/Utah/groom/wings")
        st.GetRootLayer().Save()
        tex_name = "proj_char_utah_shading_lookdev_feathers_live.tx"
        tex_rel = f"{_ROOT_REL}/shading/lookdev/feathers/live/{tex_name}"
        tp = self.project / tex_rel
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_bytes(b"tx")
        ca.create_component(self.project, _NAME, ["groom", "shading"])
        recipe = ca.current_recipe(self.project, _NAME)
        recipe["files"] += [
            {"id": "wings", "step": "groom", "source": "manual", "path": groom_rel},
            {"id": "feathers", "step": "shading", "source": "manual", "path": tex_rel,
             "kind": "shader", "targets": ["wings"]},
        ]
        ca.save_component(self.project, _NAME, recipe)
        stage = self._stage()
        from pxr import UsdShade
        mat = UsdShade.Material(stage.GetPrimAtPath("/utah/mtl/feathers"))
        self.assertTrue(mat)
        tex = UsdShade.Shader(stage.GetPrimAtPath("/utah/mtl/feathers/tex"))
        self.assertTrue(tex.GetInput("file").Get().path.endswith(tex_name))
        self.assertTrue(tex.GetInput("file").Get().resolvedPath)
        surf = mat.ComputeSurfaceSource()[0]
        self.assertEqual(surf.GetIdAttr().Get(), "UsdPreviewSurface")
        bound = UsdShade.MaterialBindingAPI(stage.GetPrimAtPath("/utah/groom/wings/groom/wings")).ComputeBoundMaterial()[0]
        self.assertEqual(str(bound.GetPath()), "/utah/mtl/feathers")

    def test_manual_files_of_any_format(self) -> None:
        ca.create_component(self.project, _NAME, ["geo"])
        recipe = ca.current_recipe(self.project, _NAME)
        for i, ext in enumerate(("usd", "usda", "usdc")):
            rel = self._manual(f"{_ROOT_REL}/geo/extra/part{i}.{ext}", f"/P{i}")
            recipe["files"].append({"id": f"m_{ext}", "step": "geo", "source": "manual", "path": rel})
        for ext in ("abc", "fbx"):
            path = self.project / _ROOT_REL / "geo" / "extra" / f"part.{ext}"
            path.write_bytes(b"")
            recipe["files"].append({"id": f"m_{ext}", "step": "geo", "source": "manual",
                                    "path": f"{_ROOT_REL}/geo/extra/part.{ext}", "prim": "/part"})
        res = ca.save_component(self.project, _NAME, recipe)
        saved = ca.current_recipe(self.project, _NAME)
        self.assertEqual([f["format"] for f in saved["files"]], ["usd", "usda", "usdc", "abc", "fbx"])
        self.assertTrue(any(".fbx : lu par Houdini seulement" in w for w in res["warnings"]), res["warnings"])
        self.assertTrue(any(".abc : lu par Houdini" in w for w in res["warnings"]), res["warnings"])
        self.assertFalse(any(".usd" in w for w in res["warnings"]), res["warnings"])
        stage = self._stage()
        self.assertEqual(stage.GetPrimAtPath("/utah").GetTypeName(), "")    # never retyped
        for ext in ("usd", "usda", "usdc"):
            self.assertTrue(stage.GetPrimAtPath(f"/utah/geo/render/m_{ext}").IsA(UsdGeom.Mesh), ext)

    def test_file_without_extension_is_refused(self) -> None:
        ca.create_component(self.project, _NAME, ["geo"])
        recipe = ca.current_recipe(self.project, _NAME)
        recipe["files"].append({"id": "noext", "step": "geo", "source": "manual", "path": "a/b/file"})
        with self.assertRaisesRegex(ValueError, "format non identifiable"):
            ca.save_component(self.project, _NAME, recipe)

    # ── targets ────────────────────────────────────────────────────────────
    def test_incompatible_target_is_refused(self) -> None:
        self._publish("geo", ["Root"])
        self._publish("rig", ["Root", "Root/Hip"])
        ca.create_component(self.project, _NAME, ["geo", "rig", "anim"])
        recipe = self._add_publishes(ca.current_recipe(self.project, _NAME))
        clip = self._manual(f"{_ROOT_REL}/anim/extra/walk.usda", "/C")
        recipe["files"].append({"id": "walk", "step": "anim", "source": "manual", "path": clip,
                                "targets": ["geo_main"]})
        with self.assertRaisesRegex(ValueError, "cible incompatible"):
            ca.save_component(self.project, _NAME, recipe)

    def test_animation_binds_its_target_rig_only_and_is_off_by_default(self) -> None:
        self._publish("geo", ["Root", "Root/Hip"])
        self._publish("rig", ["Root", "Root/Hip"])
        self._publish("anim", ["Root", "Root/Hip"], variant="walk", anim=_anim(), fmt="usda")
        ca.create_component(self.project, _NAME, ["geo", "rig", "anim"])
        recipe = self._add_publishes(ca.current_recipe(self.project, _NAME),
                                     anim_walk={"targets": ["rig_main"], "active": True})
        res = ca.save_component(self.project, _NAME, recipe)
        anim = next(f for f in ca.current_recipe(self.project, _NAME)["files"] if f["id"] == "anim_walk")
        self.assertFalse(anim["active"])                        # preview only: never on by default
        stage = self._stage()
        root = stage.GetPrimAtPath("/utah")
        self.assertEqual(root.GetVariantSet("anim_walk").GetVariantSelection(), "off")
        skel = UsdSkel.BindingAPI(stage.GetPrimAtPath("/utah/skel/Skeleton"))
        self.assertFalse(skel.GetAnimationSourceRel().GetTargets())
        root.GetVariantSet("anim_walk").SetVariantSelection("on")
        self.assertEqual(skel.GetAnimationSourceRel().GetTargets(), [Sdf.Path("/utah/anims/anim_walk")])
        self.assertTrue(stage.GetPrimAtPath("/utah/anims/anim_walk").IsA(UsdSkel.Animation))
        self.assertEqual(res["warnings"], [])

    def test_two_animations_on_one_rig_warn_and_keep_both(self) -> None:
        from features.usd_assembler import component_recipe as cr

        recipe = cr.normalize({"steps": ["rig", "anim"], "files": [
            {"id": "rig", "step": "rig", "source": "manual", "path": "r.usd"},
            {"id": "walk", "step": "anim", "source": "manual", "path": "w.usd", "targets": ["rig"]},
            {"id": "run", "step": "anim", "source": "manual", "path": "u.usd", "targets": ["rig"]},
        ]}, ["rig", "anim"])
        active = {"walk": True, "run": True}
        warns = cr.warnings(recipe, active)
        self.assertTrue(any("plusieurs animations ciblent le meme rig" in w for w in warns), warns)
        self.assertEqual(cr.effective(recipe, active), {"rig": True, "walk": True, "run": True})

    def test_shader_greyed_without_active_target_keeps_its_state(self) -> None:
        from features.usd_assembler import component_recipe as cr

        recipe = cr.normalize({"steps": ["geo", "shading"], "files": [
            {"id": "body", "step": "geo", "source": "manual", "path": "b.usd"},
            {"id": "hat", "step": "geo", "source": "manual", "path": "h.usd"},
            {"id": "skin", "step": "shading", "source": "manual", "path": "s.usd",
             "targets": ["body", "hat"]},
        ]}, ["geo", "shading"])
        self.assertEqual(cr.greyed(recipe, {"body": False}), set())
        self.assertEqual(cr.greyed(recipe, {"body": False, "hat": False}), {"skin"})
        self.assertFalse(cr.effective(recipe, {"body": False, "hat": False})["skin"])
        self.assertTrue(cr.active_map(recipe, {"body": False, "hat": False})["skin"])   # memorized
        self.assertTrue(cr.effective(recipe, {"body": True, "hat": False})["skin"])     # restored

    def test_linked_proxy_replaces_generated_one(self) -> None:
        self._publish("geo", ["Root"])
        self._publish("geo", ["Root"], variant="low", mesh="low")
        ca.create_component(self.project, _NAME, ["geo"])
        recipe = self._add_publishes(ca.current_recipe(self.project, _NAME),
                                     geo_low={"proxy_of": ["geo_main"]})
        ca.save_component(self.project, _NAME, recipe)
        stage = self._stage()
        proxy = stage.GetPrimAtPath("/utah/geo/proxy/geo_low")
        self.assertTrue(proxy.IsValid())
        self.assertEqual(UsdGeom.Imageable(proxy).ComputePurpose(), "proxy")
        self.assertTrue(stage.GetPrimAtPath("/utah/geo/proxy/geo_low/low").IsValid())
        self.assertNotEqual(UsdGeom.Imageable(stage.GetPrimAtPath("/utah/geo/render/body")).ComputePurpose(),
                            "proxy")

    # ── blocks and links (ADR 0024) ────────────────────────────────────────
    def test_link_arcs_reference_payload_sublayer(self) -> None:
        ca.create_component(self.project, _NAME)
        recipe = ca.current_recipe(self.project, _NAME)
        for fid, arc in (("ref", "reference"), ("pay", "payload"), ("sub", "sublayer")):
            # a sublayer contributes under the asset root only: its file is authored there
            prim = f"/{_NAME}/SUB" if arc == "sublayer" else f"/{fid.upper()}"
            rel = self._manual(f"{_ROOT_REL}/geo/extra/{fid}.usda", prim)
            recipe["files"].append({"id": fid, "block": "model", "step": "geo", "source": "manual",
                                    "path": rel, "arc": arc})
        ca.save_component(self.project, _NAME, recipe)
        stage = self._stage()
        self.assertTrue(stage.GetPrimAtPath("/utah/geo/render/ref/REF").IsValid() or
                        stage.GetPrimAtPath("/utah/geo/render/ref").IsA(UsdGeom.Mesh))
        pay = stage.GetPrimAtPath("/utah/geo/render/pay")
        self.assertTrue(pay.HasAuthoredPayloads())
        self.assertTrue(pay.IsA(UsdGeom.Mesh))
        self.assertTrue(stage.GetPrimAtPath("/utah/SUB").IsA(UsdGeom.Mesh))
        payload = Sdf.Layer.FindOrOpen(str(self.usd_dir / "v002" / f"{_BASE}_payload.usda"))
        self.assertEqual([p.rsplit("/", 1)[-1] for p in payload.subLayerPaths],
                         [f"{_BASE}_model.usda", "sub.usda"])
        view = ca.component_files(self.project, _NAME)
        self.assertEqual({f["id"]: f["variant_set"] for f in view["files"]}, {"ref": "ref", "pay": "pay", "sub": ""})

    def test_importer_gets_the_department_layers_to_compose_itself(self) -> None:
        # ADR 0032: FLUX Import may compose each department layer with its own arc.
        self._publish("geo", ["Root"])
        ca.create_component(self.project, _NAME, ["geo"])
        recipe = self._add_publishes(ca.current_recipe(self.project, _NAME))
        rel = self._manual(f"{_ROOT_REL}/geo/extra/sub.usda", f"/{_NAME}/SUB")
        recipe["files"].append({"id": "sub", "block": "model", "step": "geo", "source": "manual",
                                "path": rel, "arc": "sublayer"})
        ca.save_component(self.project, _NAME, recipe)
        layers = ca.component_files(self.project, _NAME)["layers"]
        self.assertEqual([(l["id"], l["link"]) for l in layers], [("model", False), ("sub", True)])
        self.assertTrue(all(Path(l["path"]).is_file() for l in layers))
        # Referenced alone under the importer's prim, the department brings its geometry.
        stage = Usd.Stage.CreateInMemory()
        prim = stage.DefinePrim("/assets/utah")
        prim.GetReferences().AddReference(layers[0]["path"])
        prim.GetVariantSets().GetVariantSet("geo_main").SetVariantSelection("on")
        meshes = [p for p in Usd.PrimRange(prim) if p.IsA(UsdGeom.Mesh)]
        self.assertTrue(meshes)

    def test_choices_are_exclusive_in_their_block(self) -> None:
        ca.create_component(self.project, _NAME)
        recipe = ca.current_recipe(self.project, _NAME)
        for fid in ("red", "blue"):
            rel = self._manual(f"{_ROOT_REL}/geo/extra/{fid}.usda", f"/{fid.upper()}")
            recipe["files"].append({"id": fid, "block": "look", "step": "geo", "source": "manual",
                                    "path": rel, "choice": fid})
        recipe["blocks"] = [dict(b, choice="blue") if b["name"] == "look" else b for b in recipe["blocks"]]
        ca.save_component(self.project, _NAME, recipe)
        saved = ca.current_recipe(self.project, _NAME)
        self.assertEqual({f["id"]: f["active"] for f in saved["files"]}, {"red": False, "blue": True})
        stage = self._stage()
        vset = stage.GetPrimAtPath("/utah").GetVariantSet("look")
        self.assertEqual(sorted(vset.GetVariantNames()), ["blue", "red"])
        self.assertEqual(vset.GetVariantSelection(), "blue")
        self.assertTrue(stage.GetPrimAtPath("/utah/geo/render/blue").IsValid())
        self.assertFalse(stage.GetPrimAtPath("/utah/geo/render/red").IsValid())
        vset.SetVariantSelection("red")
        self.assertTrue(stage.GetPrimAtPath("/utah/geo/render/red").IsValid())
        self.assertFalse(stage.GetPrimAtPath("/utah/geo/render/blue").IsValid())
        view = ca.component_files(self.project, _NAME)
        self.assertEqual({(f["id"], f["variant_set"], f["choice"]) for f in view["files"]},
                         {("red", "look", "red"), ("blue", "look", "blue")})

    def test_proxy_checkbox_stands_in_for_its_block(self) -> None:
        self._publish("geo", ["Root"])
        self._publish("geo", ["Root"], variant="low", mesh="low")
        ca.create_component(self.project, _NAME)
        recipe = self._add_publishes(ca.current_recipe(self.project, _NAME),
                                     geo_low={"block": "model", "proxy": True},
                                     geo_main={"block": "model"})
        ca.save_component(self.project, _NAME, recipe)
        low = next(f for f in ca.current_recipe(self.project, _NAME)["files"] if f["id"] == "geo_low")
        self.assertEqual(low["proxy_of"], ["geo_main"])
        stage = self._stage()
        proxy = stage.GetPrimAtPath("/utah/geo/proxy/geo_low")
        self.assertEqual(UsdGeom.Imageable(proxy).ComputePurpose(), "proxy")

    def test_proxy_menu_names_the_file_it_stands_in_for(self) -> None:
        # 2026-09-26: the menu beside "Proxy" picks one file of the component, any
        # block (a groom's proxy geometry sits in model, the groom in hair).
        from features.usd_assembler import component_recipe as cr

        link = {"source": "manual", "path": "a/x.usda"}
        r = cr.normalize({"blocks": [{"name": "model"}, {"name": "hair"}], "files": [
            dict(link, id="body", block="model", step="geo"),
            dict(link, id="fur_low", block="model", step="geo", proxy=True, proxy_of=["fur"]),
            dict(link, id="fur", block="hair", step="groom"),
            dict(link, id="body_low", block="model", step="geo", proxy=True),
        ]}, ["geo", "groom"])
        by_id = {f["id"]: f for f in r["files"]}
        self.assertEqual(by_id["fur_low"]["proxy_of"], ["fur"])
        self.assertEqual(by_id["body_low"]["proxy_of"], ["body"])      # no pick: its block

    def test_block_and_link_rules(self) -> None:
        from features.usd_assembler import component_recipe as cr

        def norm(blocks, files):
            return cr.normalize({"blocks": blocks, "files": files}, ["geo", "shading", "rig"])

        link = {"id": "a", "step": "geo", "source": "manual", "path": "a.usd"}
        self.assertEqual(norm(["model"], [dict(link, block="model")])["steps"], ["geo"])
        with self.assertRaisesRegex(ValueError, "block en double"):
            norm(["model", "Model"], [])
        with self.assertRaisesRegex(ValueError, "nom de block invalide"):
            norm(["my block"], [])
        with self.assertRaisesRegex(ValueError, "absent du component"):
            norm(["model"], [dict(link, block="look")])
        with self.assertRaisesRegex(ValueError, "ni proxy ni variante"):
            norm(["model"], [dict(link, block="model", arc="sublayer", choice="v1")])
        with self.assertRaisesRegex(ValueError, "arc inconnu"):
            norm(["model"], [dict(link, block="model", arc="inherit")])
        with self.assertRaisesRegex(ValueError, "proxy doit etre"):
            norm(["look"], [dict(link, block="look", step="shading", proxy=True)])
        # Without a blocks key: one block per step used, named after it.
        r = cr.normalize({"steps": ["geo", "shading"], "files": [link]}, ["geo", "shading"])
        self.assertEqual(([b["name"] for b in r["blocks"]], r["files"][0]["block"]), (["model", "look"], "model"))

    # ── importer ───────────────────────────────────────────────────────────
    def test_importer_view_never_saves_its_choices(self) -> None:
        self._publish("geo", ["Root"])
        ca.create_component(self.project, _NAME, ["geo"])
        ca.save_component(self.project, _NAME, self._add_publishes(ca.current_recipe(self.project, _NAME)))
        view = ca.component_files(self.project, _NAME, "live", {"geo_main": False})
        self.assertEqual(view["version"], "v002")
        self.assertEqual([(f["id"], f["variant_set"]) for f in view["files"]], [("geo_main", "geo_main")])
        self.assertTrue(ca.current_recipe(self.project, _NAME)["files"][0]["active"])
        self.assertFalse((self.usd_dir / "v003").exists())
        self.assertEqual(ca.component_files(self.project, _NAME, "v001")["files"], [])
        with self.assertRaisesRegex(ValueError, "introuvable"):
            ca.component_files(self.project, _NAME, "v009")

    def test_regeneration_is_logged_like_a_publish(self) -> None:
        import json

        self._publish("geo", ["Root"])
        ca.create_component(self.project, _NAME, ["geo"], user="adam")
        entries = json.loads((self.usd_dir / "modif_logs.json").read_text(encoding="utf-8"))
        self.assertEqual((entries[-1]["name"], entries[-1]["version"], entries[-1]["user"]),
                         (_BASE, "v001", "adam"))
        self.assertIn("component cree", entries[-1]["modification"])


if __name__ == "__main__":
    unittest.main()
