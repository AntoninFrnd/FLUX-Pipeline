# A4 (ADR 0020): the shot stage generated from the Production casting, the published
# shot departments and one animation per character.

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pxr import Sdf, Usd, UsdGeom, UsdSkel

from core import tokens_store as tok
from features.usd_assembler import assembly_v2 as av
from features.usd_assembler import shot_stage as ss
from features.usd_export import AnimData, LightAsset, MeshData, SkeletonData, publish_light_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens
from tests.usd_assembler._assets import model_text, publish_asset, rig_text

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
_BASE = "proj_sq010_sh0010_stage"
_SHOT = {"is_shot": True, "project": "proj", "ep": None, "seq": "010", "shot": "0010"}


def _rig(anim: AnimData | None = None) -> LightAsset:
    return LightAsset(
        asset="tmp",
        skeleton=SkeletonData(joints=["Root", "Root/Hip"], bind_transforms=[_ID] * 2,
                              rest_transforms=[_ID] * 2),
        meshes=[MeshData(name="body", points=[(0, 0, 0), (1, 0, 0), (1, 1, 0)],
                         face_vertex_counts=[3], face_vertex_indices=[0, 1, 2])],
        anim=anim,
    )


def _anim(times=(1001.0, 1002.0, 1003.0)) -> AnimData:
    n = len(times)
    rots = [[(0, 0, 0, 1)], [(0, 0.3826834, 0, 0.9238795)], [(0, 0.7071068, 0, 0.7071068)]]
    return AnimData(joints=["Root/Hip"], times=list(times), translations=[[(0, 0, 0)]] * n,
                    rotations=(rots * n)[:n], scales=[[(1, 1, 1)]] * n, fps=24.0)


def _production(links=None, shot_links=None, *, inherit=True, frame_range=None) -> dict:
    shot = {"id": "shot_1", "seq_id": "seq_1", "name": "0010", "inherit_assets": inherit,
            "assets": shot_links or [], "tasks": []}
    if frame_range:
        shot["frame_start"], shot["frame_end"] = frame_range
    return {"version": 1,
            "sequences": [{"id": "seq_1", "name": "010", "assets": links or [], "tasks": []}],
            "shots": [shot],
            "assets": [{"id": "asset_dingo", "type": "char", "name": "dingo", "tasks": []}],
            "asset_groups": []}


class ShotStage(unittest.TestCase):
    def setUp(self) -> None:
        env = mock.patch.dict(os.environ, {"FLUX_PROXY_USD": "0"})
        env.start()
        self.addCleanup(env.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["name"]["dingo"] = "char"
        tokens["seq"]["010"] = None
        tokens["shot"]["010/0010"] = {}
        tok.save_tokens(self.project, tokens)
        publish_asset(self.project, "dingo", "geo", model_text("dingo"))
        publish_asset(self.project, "dingo", "rig", rig_text("dingo"))

    def _publish_shot(self, asset: LightAsset, step: str, task: str, variant: str = "main") -> dict:
        toks = {**_SHOT, "step": step, "task": task, "variant": variant}
        return publish_light_asset(asset, self.project, fmt="usda", dest_dir=layout.variant_dir(self.project, toks),
                                   base_name=f"proj_sq010_sh0010_{step}_{task}_{variant}", user="adam")

    def _publish_anim(self, character="dingo", times=(1001.0, 1002.0, 1003.0), variant="main") -> dict:
        return self._publish_shot(_rig(_anim(times)), "anim", character, variant)

    def _write(self, production, **kw) -> dict:
        return ss.write_stage(self.project, "010", "0010", production=production, **kw)

    def test_casting_becomes_one_prim_per_instance(self) -> None:
        prod = _production([{"id": "asset_dingo", "ref": "char/dingo", "count": 2}], frame_range=(1001, 1100))
        res = self._write(prod)
        self.assertEqual(res["version"], "v001")
        stage = Usd.Stage.Open(str(res["live"]))
        for n in ("01", "02"):
            prim = stage.GetPrimAtPath(f"/assets/char/dingo_{n}")
            self.assertTrue(prim, n)
            self.assertTrue(prim.IsA(UsdSkel.Root))         # typeless casting prim: SkelRoot comes through
            self.assertTrue(stage.GetPrimAtPath(f"/assets/char/dingo_{n}/geo/render/body"))
            # R1: contiguous model hierarchy, the casting instance is a real model.
            self.assertTrue(Usd.ModelAPI(prim).IsModel(), n)
        self.assertEqual(Usd.ModelAPI(stage.GetPrimAtPath("/assets")).GetKind(), "group")
        self.assertEqual(Usd.ModelAPI(stage.GetPrimAtPath("/assets/char")).GetKind(), "group")
        self.assertEqual((stage.GetStartTimeCode(), stage.GetEndTimeCode()), (1001.0, 1100.0))
        self.assertEqual(stage.GetTimeCodesPerSecond(), 24.0)
        self.assertEqual(UsdGeom.GetStageMetersPerUnit(stage), 1.0)
        # Relative paths only (ADR 0010).
        casting = Sdf.Layer.FindOrOpen(str(res["entry"].parent / f"{_BASE}_casting.usda"))
        ref = casting.GetPrimAtPath("/assets/char/dingo_01").referenceList.prependedItems[0]
        self.assertFalse(os.path.isabs(ref.assetPath))

    def test_the_animation_lands_on_its_character(self) -> None:
        self._publish_anim()
        prod = _production([{"id": "asset_dingo", "ref": "char/dingo", "count": 2}], frame_range=(1001, 1003))
        res = self._write(prod)
        stage = Usd.Stage.Open(str(res["live"]))
        cache = UsdSkel.Cache()
        for n, animated in (("01", True), ("02", False)):
            root = UsdSkel.Root(stage.GetPrimAtPath(f"/assets/char/dingo_{n}"))
            cache.Populate(root, Usd.PrimDefaultPredicate)
            skel = UsdSkel.Skeleton(stage.GetPrimAtPath(f"/assets/char/dingo_{n}/skel/Skeleton"))
            query = cache.GetSkelQuery(skel)
            self.assertEqual(bool(query.GetAnimQuery()), animated, n)

    def test_anim_variants_become_a_variant_set(self) -> None:
        # 2026-09-27: the same character in block and polish, chosen per shot in
        # FLUX Shot Import: one variant per sub-task, polish selected.
        for sub, times in (("block", (1001.0, 1002.0)), ("polish", (1001.0, 1002.0, 1003.0))):
            self._publish_anim("dingo", times, variant=sub)
        res = self._write(_production([{"id": "asset_dingo", "ref": "char/dingo"}]))
        stage = Usd.Stage.Open(str(res["live"]))
        prim = stage.GetPrimAtPath("/assets/char/dingo_01")
        vset = prim.GetVariantSets().GetVariantSet(ss.ANIM_VARIANT_SET)
        self.assertEqual(sorted(vset.GetVariantNames()), ["block", "polish"])
        self.assertEqual(vset.GetVariantSelection(), "polish")
        self.assertEqual((stage.GetStartTimeCode(), stage.GetEndTimeCode()), (1001.0, 1003.0))
        # Switching the variant swaps the animation (the block one is 2 frames long).
        anim = UsdSkel.Animation(stage.GetPrimAtPath("/assets/char/dingo_01/skel/Anim"))
        self.assertEqual(len(anim.GetRotationsAttr().GetTimeSamples()), 3)
        vset.SetVariantSelection("block")
        anim = UsdSkel.Animation(stage.GetPrimAtPath("/assets/char/dingo_01/skel/Anim"))
        self.assertEqual(len(anim.GetRotationsAttr().GetTimeSamples()), 2)

    def test_an_animation_without_casting_adds_the_character(self) -> None:
        self._publish_anim("dingo2")
        prod = _production()
        res = self._write(prod)
        stage = Usd.Stage.Open(str(res["live"]))
        self.assertTrue(stage.GetPrimAtPath("/assets/char/dingo_02"))
        self.assertTrue(stage.GetPrimAtPath("/assets/char/dingo_01"))
        self.assertTrue(any("ajoute au casting" in w for w in res["warnings"]))
        link = prod["shots"][0]["assets"][0]
        self.assertEqual((link["id"], link["count"], link["origin"]), ("asset_dingo", 2, "auto"))
        # No frame range in Production: the animation's one, with a warning.
        self.assertEqual((stage.GetStartTimeCode(), stage.GetEndTimeCode()), (1001.0, 1003.0))

    def test_an_animation_longer_than_the_shot_is_reported(self) -> None:
        self._publish_anim()
        res = self._write(_production([{"id": "asset_dingo", "ref": "char/dingo"}], frame_range=(1001, 1002)))
        self.assertTrue(any("hors de la plage" in w for w in res["warnings"]), res["warnings"])

    def test_missing_departments_are_skipped_with_a_warning(self) -> None:
        res = self._write(_production([{"id": "asset_dingo", "ref": "char/dingo"}]))
        self.assertTrue(any("layout" in w for w in res["warnings"]))
        entry = Sdf.Layer.FindOrOpen(str(res["entry"]))
        # No step published: render + casting only (ADR 0038: no shot light layer made).
        self.assertEqual(list(entry.subLayerPaths), [f"./{_BASE}_render.usda", f"./{_BASE}_casting.usda"])

    def _publish_layout(self, *names: str) -> None:
        from features.usd_export.contract import CameraData

        cams = [CameraData(name=n, transform=(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)) for n in names]
        self._publish_shot(LightAsset(asset="tmp", skeleton=SkeletonData([], [], []), cameras=cams),
                           "layout", "layout")

    def test_render_layer_holds_one_settings_per_renderer(self) -> None:
        from pxr import UsdRender

        self._publish_layout("witness", "cam_0010")
        res = self._write(_production([{"id": "asset_dingo", "ref": "char/dingo"}]))
        entry = Sdf.Layer.FindOrOpen(str(res["entry"]))
        self.assertEqual(entry.subLayerPaths[0], f"./{_BASE}_render.usda")
        self.assertEqual(entry.pseudoRoot.GetInfo("renderSettingsPrimPath"), "/Render/karma")
        stage = Usd.Stage.Open(str(res["live"]))
        for renderer, aovs in (("karma", ["C"]), ("renderman", ["Ci", "a"])):
            rs = UsdRender.Settings(stage.GetPrimAtPath(f"/Render/{renderer}"))
            self.assertTrue(rs, renderer)
            self.assertEqual(rs.GetCameraRel().GetTargets(), [Sdf.Path("/cameras/cam_0010")])
            self.assertEqual(tuple(rs.GetResolutionAttr().Get()), (1920, 1080))
            self.assertEqual(list(rs.GetIncludedPurposesAttr().Get()), ["default", "render"])
            product = UsdRender.Product(stage.GetPrimAtPath(rs.GetProductsRel().GetTargets()[0]))
            self.assertEqual(product.GetProductNameAttr().Get(), "proj_sq010_sh0010.$F4.exr")
            names = [UsdRender.Var(stage.GetPrimAtPath(p)).GetSourceNameAttr().Get()
                     for p in product.GetOrderedVarsRel().GetTargets()]
            self.assertEqual(names, aovs)
        self.assertTrue(any("2 cameras" in w for w in res["warnings"]), res["warnings"])

    def test_render_settings_for_tractor(self) -> None:
        from features.usd_assembler.shot_render import stage_settings

        self._publish_layout("shotCam")
        res = self._write(_production([{"id": "asset_dingo", "ref": "char/dingo"}]))
        self.assertEqual(stage_settings(res["entry"], "renderman"), "/Render/renderman")
        self.assertEqual(stage_settings(res["live"], "karma"), "/Render/karma")
        self.assertEqual(stage_settings(res["entry"], "arnold"), "")
        summary = ss.shot_summary(self.project, "010", "0010",
                                  _production([{"id": "asset_dingo", "ref": "char/dingo"}]))
        self.assertEqual(summary["render"], {"camera": "/cameras/shotCam", "resolution": [1920, 1080]})

    def test_old_stage_without_render_layer_gets_no_settings(self) -> None:
        from features.usd_assembler.shot_render import stage_settings

        res = self._write(_production([{"id": "asset_dingo", "ref": "char/dingo"}]))
        (res["entry"].parent / f"{_BASE}_render.usda").unlink()
        self.assertEqual(stage_settings(res["entry"], "karma"), "")

    def test_nothing_changed_means_no_new_version(self) -> None:
        prod = _production([{"id": "asset_dingo", "ref": "char/dingo"}])
        self.assertEqual(self._write(prod)["version"], "v001")
        self.assertIsNone(self._write(prod)["version"])
        prod["sequences"][0]["assets"][0]["count"] = 2
        self.assertEqual(self._write(prod)["version"], "v002")

    def test_publishing_a_shot_animation_regenerates_the_stage(self) -> None:
        (self.project / "production.json").write_text(json.dumps(
            _production([{"id": "asset_dingo", "ref": "char/dingo"}])), encoding="utf-8")
        self._publish_anim()
        self.assertEqual(ss.stage_versions(self.project, "010", "0010"), ["v001"])
        # The project is not in the workspace: its production.json is never rewritten.
        self.assertNotIn('"origin"', (self.project / "production.json").read_text(encoding="utf-8"))

    def test_frozen_stage_points_at_versions(self) -> None:
        self._publish_anim()
        prod = _production([{"id": "asset_dingo", "ref": "char/dingo"}])
        res = self._write(prod, frozen=True)
        anim = Sdf.Layer.FindOrOpen(str(res["entry"].parent / f"{_BASE}_animation.usda"))
        ref = anim.GetPrimAtPath("/assets/char/dingo_01").referenceList.prependedItems[0]
        self.assertIn("/v001/", ref.assetPath)

    def test_summary_for_the_usd_page(self) -> None:
        prod = _production([{"id": "asset_dingo", "ref": "char/dingo"}])
        self.assertEqual(ss.shot_summary(self.project, "010", "0010", prod)["state"], "none")
        self._write(prod)
        summary = ss.shot_summary(self.project, "010", "0010", prod)
        self.assertEqual(summary["state"], "up_to_date")
        self.assertEqual(summary["casting"][0]["prim"], "/assets/char/dingo_01")
        prod["sequences"][0]["assets"][0]["count"] = 3
        self.assertEqual(ss.shot_summary(self.project, "010", "0010", prod)["state"], "outdated")

    def test_route_returns_one_shot_for_the_task_panel(self) -> None:
        import asyncio
        from routers import usd_assembler as router

        prod = _production([{"id": "asset_dingo", "ref": "char/dingo"}])
        self._write(prod)
        with mock.patch.object(router, "_resolve_project", return_value=("proj", str(self.project))), \
                mock.patch.object(ss, "load_project_production", return_value=(prod, True)), \
                mock.patch.object(ss, "list_shots", side_effect=AssertionError("all shots summarised")):
            out = asyncio.run(router.list_usd_shots(project="proj", seq="010", shot="0010"))
        self.assertEqual([(s["seq"], s["shot"], s["state"]) for s in out["shots"]],
                         [("010", "0010", "up_to_date")])

    def test_the_importer_library_offers_the_shot_as_a_sublayer(self) -> None:
        from features.importer.library_import import (
            importer_source_for_file, library_items, resolve_library_item,
        )

        self.assertNotIn("shot:010/0010", [i["key"] for i in library_items(self.project)])
        res = self._write(_production([{"id": "asset_dingo", "ref": "char/dingo"}]))
        item = next(i for i in library_items(self.project) if i["key"] == "shot:010/0010")
        self.assertEqual(item["versions"], ["live", "v001"])
        r = resolve_library_item(self.project, "shot:010/0010", "live")
        self.assertEqual((r["ok"], r["kind"]), (True, "shot"))
        self.assertEqual(Path(r["path"]), res["live"])
        src = importer_source_for_file(self.project, res["live"])
        self.assertEqual((src["lib_item"], src["lib_version"]), ("shot:010/0010", "live"))
        src = importer_source_for_file(self.project, res["entry"])
        self.assertEqual(src["lib_version"], "v001")

    def test_the_shot_light_rig_is_published_and_joins_the_stage(self) -> None:
        from features.usd_assembler.shot_light import list_stage_shots, publish_shot_light

        prod = _production([{"id": "asset_dingo", "ref": "char/dingo"}], frame_range=(1001, 1010))
        (self.project / "production.json").write_text(json.dumps(prod), encoding="utf-8")
        self._write(prod)
        shots = list_stage_shots(self.project)
        self.assertEqual([(s["seq"], s["shot"], s["range"]) for s in shots],
                         [("010", "0010", [1001, 1010])])
        # What the FLUX Shot node exports: the layers after its Layer Break (lights only).
        src = Path(self._tmp.name) / "light.usda"
        layer = Sdf.Layer.CreateNew(str(src))
        Sdf.CreatePrimInLayer(layer, "/lights/key").specifier = Sdf.SpecifierDef
        layer.GetPrimAtPath("/lights/key").typeName = "DistantLight"
        layer.Save()
        res = publish_shot_light(src, self.project, "010", "0010", user="adam")
        self.assertEqual((res["base"], res["version"]), ("proj_sq010_sh0010_light_lighting_main", "v001"))
        self.assertTrue(str(res["live"]).replace("\\", "/").endswith(
            "shots/010/0010/light/lighting/main/live/proj_sq010_sh0010_light_lighting_main_live.usda"))
        self.assertEqual(res["stage"], "v002")              # the stage now sublayers the light rig
        stage = Usd.Stage.Open(str(ss.live_file(self.project, "010", "0010")))
        self.assertTrue(stage.GetPrimAtPath("/lights/key"))
        entry = Sdf.Layer.FindOrOpen(str(ss.version_entry(self.project, "010", "0010", "v002")))
        self.assertIn("light_lighting_main_live.usda", entry.subLayerPaths[0])   # lighting = strongest

    def test_a_light_export_of_edits_only_is_refused(self) -> None:
        from features.usd_assembler.shot_light import publish_shot_light

        src = Path(self._tmp.name) / "edits.usda"
        layer = Sdf.Layer.CreateNew(str(src))
        spec = Sdf.CreatePrimInLayer(layer, "/lights/key")      # "over" only: edits a published light
        spec.specifier = Sdf.SpecifierOver
        layer.GetPrimAtPath("/lights").specifier = Sdf.SpecifierOver
        layer.Save()
        with self.assertRaises(ValueError):
            publish_shot_light(src, self.project, "010", "0010")

    def test_sublayers_are_dropped_from_the_published_light_rig(self) -> None:
        from features.usd_assembler.shot_light import publish_shot_light

        prod = _production([{"id": "asset_dingo", "ref": "char/dingo"}], frame_range=(1001, 1010))
        (self.project / "production.json").write_text(json.dumps(prod), encoding="utf-8")
        self._write(prod)
        src = Path(self._tmp.name) / "light.usda"
        layer = Sdf.Layer.CreateNew(str(src))
        layer.subLayerPaths = [f"../{_BASE}_live.usda"]
        Sdf.CreatePrimInLayer(layer, "/lights/key").specifier = Sdf.SpecifierDef
        layer.Save()
        res = publish_shot_light(src, self.project, "010", "0010", user="adam")
        self.assertEqual(len(res["warnings"]), 1)
        published = Sdf.Layer.FindOrOpen(str(res["root"]))
        self.assertEqual(list(published.subLayerPaths), [])

    def test_an_empty_light_export_is_refused(self) -> None:
        from features.usd_assembler.shot_light import publish_shot_light

        src = Path(self._tmp.name) / "empty.usda"
        Sdf.Layer.CreateNew(str(src)).Save()
        with self.assertRaises(ValueError):
            publish_shot_light(src, self.project, "010", "0010")


_LINK = {"id": "asset_dingo", "ref": "char/dingo"}


class CastingVersionPin(unittest.TestCase):
    """ADR 0048: a casting link may pin a decor to a vNNN. An asset has no version of its own: it follows live."""

    setUp = ShotStage.setUp
    _write = ShotStage._write

    def _casting_ref(self, res: dict, prim: str = "/assets/char/dingo_01") -> str:
        layer = Sdf.Layer.FindOrOpen(str(res["entry"].parent / f"{_BASE}_casting.usda"))
        return layer.GetPrimAtPath(prim).referenceList.prependedItems[0].assetPath

    def test_old_links_without_the_field_follow_live(self) -> None:
        res = self._write(_production([dict(_LINK)]))
        self.assertIn("component/main/proj_char_dingo_component_main.usda", self._casting_ref(res))
        self.assertEqual(ss.read_casting(_production([dict(_LINK)]), "010", "0010")[0]["version"], "")

    def _town(self) -> dict:
        """A decor with two versions, and the casting link to it."""
        av.create_assembly(self.project, "town")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "dingo"}])
        return {"id": "asset_town", "ref": "set/town"}

    def _town_production(self, link: dict, shot_links=None) -> dict:
        production = _production([link], shot_links)
        production["assets"].append({"id": "asset_town", "type": "set", "name": "town", "tasks": []})
        return production

    def test_a_pinned_decor_stays_on_its_version(self) -> None:
        link = self._town()
        res = self._write(self._town_production({**link, "version": "v001"}))
        self.assertTrue(self._casting_ref(res, "/sets/town").endswith("v001/proj_set_town_assembly_v001.usda"))
        stage = Usd.Stage.Open(str(res["live"]))
        prim = stage.GetPrimAtPath("/sets/town")
        self.assertEqual(prim.GetCustomDataByKey("flux:pinned_version"), "v001")

    def test_the_shot_pin_wins_over_the_sequence_pin(self) -> None:
        link = self._town()
        prod = self._town_production({**link, "version": "v001"}, [{**link, "version": "v002"}])
        self.assertEqual(ss.read_casting(prod, "010", "0010")[0]["version"], "v002")
        self.assertIn("/v002/", self._casting_ref(self._write(prod), "/sets/town"))
        # A shot link without pin (auto-cast) keeps the sequence's.
        prod = _production([{**_LINK, "version": "v001"}], [{**_LINK, "count": 2, "origin": "auto"}])
        self.assertEqual(ss.read_casting(prod, "010", "0010")[0]["version"], "v001")

    def test_the_pin_of_an_asset_falls_back_on_live_with_a_warning(self) -> None:
        res = self._write(_production([{**_LINK, "version": "v009"}]))
        self.assertIn("component/main/proj_char_dingo_component_main.usda", self._casting_ref(res))
        self.assertTrue(any("v009" in w and "live" in w for w in res["warnings"]), res["warnings"])

    def test_changing_the_pin_writes_a_new_stage_version(self) -> None:
        prod = self._town_production({**self._town(), "version": "v001"})
        self.assertEqual(self._write(prod)["version"], "v001")
        self.assertIsNone(self._write(prod)["version"])            # nothing changed
        prod["sequences"][0]["assets"][0]["version"] = "v002"
        self.assertEqual(self._write(prod)["version"], "v002")
        prod["sequences"][0]["assets"][0]["version"] = ""           # back to LIVE
        self.assertEqual(self._write(prod)["version"], "v003")

    def test_a_new_decor_version_does_not_move_a_pinned_one(self) -> None:
        prod = self._town_production({**self._town(), "version": "v001"})
        self.assertEqual(self._write(prod)["version"], "v001")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "dingo"}])
        self.assertIsNone(self._write(prod)["version"])
        summary = ss.shot_summary(self.project, "010", "0010", prod)
        self.assertEqual((summary["casting"][0]["version"], summary["casting"][0]["latest_version"]),
                         ("v001", "v003"))

    def test_production_edit_of_a_pin_alone_changes_the_shot_keys(self) -> None:
        from routers.production import _shot_keys

        before = _production([dict(_LINK)])
        after = _production([{**_LINK, "version": "v001"}])
        self.assertNotEqual(_shot_keys(before), _shot_keys(after))
        self.assertEqual(_shot_keys(after), _shot_keys(_production([{**_LINK, "version": "v001"}])))


if __name__ == "__main__":
    unittest.main()
