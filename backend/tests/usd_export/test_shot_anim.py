# A skeleton animation is published per shot and per character (2026-09-18, ADR 0097):
# proj_sq{seq}_sh{shot}_anim_{character}_{variant}, the task slot is the character.
# Motion only (moving joints + frame range + fps), it animates the asset it is
# referenced onto. Naming rules themselves: test_departments.

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pxr import Sdf, Usd, UsdSkel

from core import tokens_store as tok
from features.usd_assembler.component_auto import add_proposed, component_live
from features.usd_export import AnimData, LightAsset, MeshData, SkeletonData, publish_light_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
_JOINTS = ["Root", "Root/Hip"]
_TASKS = {"geo": "modeling", "rig": "rigging", "anim": "animation"}
_SHOT_BASE = "proj_sq010_sh0010_anim_dingo_main"


def _rig(anim: AnimData | None = None) -> LightAsset:
    return LightAsset(
        asset="tmp",
        skeleton=SkeletonData(joints=_JOINTS, bind_transforms=[_ID] * 2, rest_transforms=[_ID] * 2),
        meshes=[MeshData(name="body", points=[(0, 0, 0), (1, 0, 0), (1, 1, 0)],
                         face_vertex_counts=[3], face_vertex_indices=[0, 1, 2])],
        anim=anim,
    )


def _skinned_rig() -> LightAsset:
    rig = _rig()
    body = rig.meshes[0]
    body.joint_indices, body.joint_weights, body.influences_per_point = [1, 1, 0], [1.0, 1.0, 1.0], 1
    return rig


def _anim(joints=("Root/Hip",)) -> AnimData:
    n = len(joints)
    return AnimData(joints=list(joints), times=[1001.0, 1002.0, 1003.0],
                    translations=[[(0, 0, 0)] * n] * 3,
                    rotations=[[(0, 0, 0, 1)] * n, [(0, 0.3826834, 0, 0.9238795)] * n,
                               [(0, 0.7071068, 0, 0.7071068)] * n],
                    scales=[[(1, 1, 1)] * n] * 3, fps=25.0)


class ShotAnimPublish(unittest.TestCase):
    def setUp(self) -> None:
        env = mock.patch.dict(os.environ, {"FLUX_PROXY_USD": "1"})
        env.start()
        self.addCleanup(env.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["name"].update({"dingo": "char", "marie": "char"})
        tokens["seq"]["010"] = None
        tokens["shot"]["010/0010"] = {}
        tok.save_tokens(self.project, tokens)
        # The asset: geometry (geo), then skeleton + skin weights (rig, ADR 0034).
        self._publish_asset("dingo", "geo", _rig())
        add_proposed(self.project, "dingo", ["geo", "rig"])  # components are created by hand (ADR 0023)
        self.rig_res = self._publish_asset("dingo", "rig", _skinned_rig())
        add_proposed(self.project, "dingo")
        self.dest = layout.variant_dir(self.project, {
            "is_shot": True, "project": "proj", "seq": "010", "shot": "0010", "step": "anim",
            "task": "dingo", "variant": "main"})

    def _publish_asset(self, name: str, step: str, asset: LightAsset, variant: str = "main") -> dict:
        toks = {"project": "proj", "type": "char", "name": name, "step": step, "task": _TASKS[step],
                "variant": variant}
        return publish_light_asset(asset, self.project, fmt="usda",
                                   dest_dir=layout.variant_dir(self.project, toks),
                                   base_name=f"proj_char_{name}_{step}_{_TASKS[step]}_{variant}",
                                   user="adam")

    def _publish(self, anim: AnimData | None = None) -> dict:
        return publish_light_asset(_rig(anim or _anim()), self.project, fmt="usda",
                                   dest_dir=self.dest, base_name=_SHOT_BASE, user="adam")

    def test_the_shot_dest_is_the_shot_layout(self) -> None:
        self.assertEqual(self.dest, self.project / "shots" / "010" / "0010" / "anim" / "dingo" / "main")

    def test_only_the_motion_is_published(self) -> None:
        res = self._publish()
        self.assertEqual(sorted(res["layers"]), ["anim", "root"])
        self.assertEqual(res["warnings"][0][:9], "geometrie")
        layer = Sdf.Layer.FindOrOpen(str(res["layers"]["anim"]))
        self.assertEqual(layer.defaultPrim, "dingo")
        self.assertEqual(layer.GetPrimAtPath("/dingo").specifier, Sdf.SpecifierOver)
        self.assertIsNotNone(layer.GetPrimAtPath("/dingo/skel/Anim"))
        self.assertIsNone(layer.GetPrimAtPath("/dingo/skel/Skeleton"))
        self.assertIsNone(layer.GetPrimAtPath("/dingo/geo"))
        root = Sdf.Layer.FindOrOpen(str(res["version_root"]))
        self.assertEqual((root.startTimeCode, root.endTimeCode, root.timeCodesPerSecond),
                         (1001.0, 1003.0, 25.0))
        self.assertEqual(res["root"], self.dest / "live" / f"{_SHOT_BASE}_live.usda")
        # No proxy for a motion (no render mesh): no stub file either.
        self.assertEqual(list(res["folder"].glob("*.proxy.usda")), [])

    def test_a_second_character_of_the_same_asset_is_numbered(self) -> None:
        dest = self.dest.parent.parent / "dingo2" / "main"
        res = publish_light_asset(_rig(_anim()), self.project, fmt="usda", dest_dir=dest,
                                  base_name="proj_sq010_sh0010_anim_dingo2_main")
        self.assertEqual(Sdf.Layer.FindOrOpen(str(res["layers"]["anim"])).defaultPrim, "dingo")

    def test_a_task_that_is_no_asset_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            publish_light_asset(_rig(_anim()), self.project, fmt="usda", dest_dir=self.dest,
                                base_name="proj_sq010_sh0010_anim_nobody_main")

    def test_referenced_on_the_asset_it_animates_it(self) -> None:
        res = self._publish()
        stage = Usd.Stage.CreateInMemory()
        prim = stage.DefinePrim("/assets/dingo")
        prim.GetReferences().AddReference(str(component_live(self.project, "dingo")))
        prim.GetReferences().AddReference(str(res["root"]))
        skel = UsdSkel.Skeleton(stage.GetPrimAtPath("/assets/dingo/skel/Skeleton"))
        query = UsdSkel.Cache().GetSkelQuery(skel)
        self.assertTrue(query.GetAnimQuery())
        self.assertEqual(list(query.GetAnimQuery().GetJointOrder()), ["Root/Hip"])

    def test_the_rig_puts_its_weights_on_the_model_geometry(self) -> None:
        # ADR 0034: the rig layer overrides the model's mesh and its proxy with the skin.
        self.assertFalse([w for w in self.rig_res["warnings"] if "geo " in w], self.rig_res["warnings"])
        stage = Usd.Stage.Open(str(component_live(self.project, "dingo")))
        self.assertEqual(stage.GetPrimAtPath("/dingo").GetTypeName(), "SkelRoot")
        for path in ("/dingo/geo/render/body", "/dingo/geo/proxy/body"):
            binding = UsdSkel.BindingAPI(stage.GetPrimAtPath(path))
            self.assertEqual(list(binding.GetJointIndicesPrimvar().Get()), [1, 1, 0], path)
            self.assertEqual(binding.GetSkeletonRel().GetTargets(), [Sdf.Path("/dingo/skel/Skeleton")])
        # The rig file itself carries no geometry, only overrides.
        layer = Sdf.Layer.FindOrOpen(str(self.rig_res["layers"]["skel"]))
        self.assertEqual(layer.GetPrimAtPath("/dingo/geo/render/body").specifier, Sdf.SpecifierOver)
        self.assertNotIn("model", self.rig_res["layers"])

    def test_the_rig_finds_the_geo_without_a_component(self) -> None:
        # Live 2026-09-26 (marie): geo published, no component created yet (ADR 0023):
        # the rig reads the geo live/ itself, no warning, the proxy gets its weights.
        self._publish_asset("marie", "geo", _rig())
        res = self._publish_asset("marie", "rig", _skinned_rig())
        self.assertFalse([w for w in res["warnings"] if "geo " in w], res["warnings"])
        layer = Sdf.Layer.FindOrOpen(str(res["layers"]["skel"]))
        self.assertIsNotNone(layer.GetPrimAtPath("/marie/geo/proxy/body"))

    def test_a_new_geo_asks_for_the_rig_again(self) -> None:
        # The rig's weights sit on the previous geometry and proxy (ADR 0034).
        res = self._publish_asset("dingo", "geo", _rig())
        self.assertTrue(any("republie le rig" in w for w in res["warnings"]), res["warnings"])

    def test_the_production_usd_task_lists_the_component(self) -> None:
        # 2026-09-26: the asset's "USD assemble" task in the Production tab.
        from features.usd_assembler.library import asset_usd

        info = asset_usd(self.project, "dingo")
        comp = info["component"]
        self.assertEqual(info["type"], "char")
        self.assertEqual(sorted({f["step"] for f in comp["files"]}), ["geo", "rig"])
        self.assertEqual(comp["version"], comp["versions"][-1])
        self.assertIsNone(info["assembly"])
        self.assertIsNone(asset_usd(self.project, "nobody")["component"])

    def test_an_asset_clip_checks_the_rig_without_a_component(self) -> None:
        # Live 2026-09-26: an anim clip of marie warned "squelette non verifie" while the
        # rig was published: the check read the component only.
        self._publish_asset("marie", "rig", _skinned_rig())
        res = self._publish_asset("marie", "anim", _rig(_anim(joints=("Root/Tail",))), variant="smooth")
        self.assertFalse([w for w in res["warnings"] if "non verifie" in w], res["warnings"])
        self.assertTrue(any("Root/Tail" in w for w in res["warnings"]), res["warnings"])

    def test_joints_missing_from_the_rig_are_reported(self) -> None:
        res = self._publish(_anim(joints=("Root/Tail",)))
        self.assertTrue(any("absent" in w and "Root/Tail" in w for w in res["warnings"]), res["warnings"])

    def test_a_rig_imported_in_maya_keeps_matching(self) -> None:
        # mayaUsd adds a root joint named after the Skeleton prim: Skeleton/Root/Hip.
        res = self._publish(_anim(joints=("Skeleton/Root/Hip",)))
        layer = Sdf.Layer.FindOrOpen(str(res["layers"]["anim"]))
        joints = layer.GetAttributeAtPath("/dingo/skel/Anim.joints").default
        self.assertEqual(list(joints), ["Root/Hip"])
        self.assertTrue(any("Skeleton" in w for w in res["warnings"]))

    def test_the_anim_node_lists_it_by_tokens(self) -> None:
        from features.importer.shot_anim import list_shot_anims

        self._publish()
        self._publish()
        items = list_shot_anims(self.project)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual((item["seq"], item["shot"], item["step"], item["character"], item["name"],
                          item["variant"]), ("010", "0010", "anim", "dingo", "dingo", "main"))
        self.assertEqual(list(item["versions"]), ["v001", "v002"])
        self.assertEqual(Path(item["live"]), self.dest / "live" / f"{_SHOT_BASE}_live.usda")

    def test_no_motion_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            publish_light_asset(_rig(None), self.project, fmt="usda", dest_dir=self.dest,
                                base_name=_SHOT_BASE)


if __name__ == "__main__":
    unittest.main()
