# The animation clip of an asset: motion only (moving joints + frame range + fps), it animates the asset it is
# referenced onto. The animation of a shot is published by its elements, elsewhere.

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pxr import Sdf, Usd, UsdSkel

from core import tokens_store as tok
from features.usd_export import AnimData, LightAsset, MeshData, SkeletonData, publish_light_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens
from tests.usd_assembler._assets import component_of, model_text, publish_asset, rig_text

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
_JOINTS = ["Root", "Root/Hip"]
_BASE = "proj_char_dingo_anim_animation_main"


def _rig(anim: AnimData | None = None) -> LightAsset:
    return LightAsset(
        asset="tmp",
        skeleton=SkeletonData(joints=_JOINTS, bind_transforms=[_ID] * 2, rest_transforms=[_ID] * 2),
        meshes=[MeshData(name="body", points=[(0, 0, 0), (1, 0, 0), (1, 1, 0)],
                         face_vertex_counts=[3], face_vertex_indices=[0, 1, 2])],
        anim=anim,
    )


def _anim(joints=("Root/Hip",)) -> AnimData:
    n = len(joints)
    return AnimData(joints=list(joints), times=[1001.0, 1002.0, 1003.0],
                    translations=[[(0, 0, 0)] * n] * 3,
                    rotations=[[(0, 0, 0, 1)] * n, [(0, 0.3826834, 0, 0.9238795)] * n,
                               [(0, 0.7071068, 0, 0.7071068)] * n],
                    scales=[[(1, 1, 1)] * n] * 3, fps=25.0)


class AnimClipPublish(unittest.TestCase):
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
        tok.save_tokens(self.project, tokens)
        publish_asset(self.project, "dingo", "geo", model_text("dingo"))
        publish_asset(self.project, "dingo", "rig", rig_text("dingo"))
        self.dest = layout.variant_dir(self.project, {
            "project": "proj", "type": "char", "name": "dingo", "step": "anim", "task": "animation",
            "variant": "main"})

    def _publish(self, anim: AnimData | None = None) -> dict:
        return publish_light_asset(_rig(anim or _anim()), self.project, fmt="usda",
                                   dest_dir=self.dest, base_name=_BASE, user="adam")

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
        self.assertEqual(res["root"], self.dest / "live" / f"{_BASE}_live.usda")
        # No proxy for a motion (no render mesh): no stub file either.
        self.assertEqual(list(res["folder"].glob("*.proxy.usda")), [])

    def test_an_assembly_that_did_not_follow_is_in_the_warnings(self) -> None:
        hooked = {"asset": None, "asset_problem": "file held open"}
        with mock.patch("features.usd.publish_hooks.after_usd_publish", return_value=hooked):
            self.assertIn("file held open", self._publish()["warnings"])

    def test_referenced_on_the_asset_it_animates_it(self) -> None:
        res = self._publish()
        stage = Usd.Stage.CreateInMemory()
        prim = stage.DefinePrim("/assets/dingo")
        prim.GetReferences().AddReference(str(component_of(self.project, "dingo")))
        prim.GetReferences().AddReference(str(res["root"]))
        skel = UsdSkel.Skeleton(stage.GetPrimAtPath("/assets/dingo/skel/Skeleton"))
        query = UsdSkel.Cache().GetSkelQuery(skel)
        self.assertTrue(query.GetAnimQuery())
        self.assertEqual(list(query.GetAnimQuery().GetJointOrder()), ["Root/Hip"])

    def test_the_production_usd_task_lists_the_component(self) -> None:
        # 2026-09-26: the asset's "USD assemble" task in the Production tab.
        from features.usd_assembler.library import asset_usd

        info = asset_usd(self.project, "dingo")
        comp = info["component"]
        self.assertEqual(info["type"], "char")
        self.assertEqual([d["department"] for d in comp["departments"]], ["geometry", "rig"])
        self.assertIsNone(info["assembly"])
        self.assertIsNone(asset_usd(self.project, "nobody")["component"])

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

    def test_no_motion_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            publish_light_asset(_rig(None), self.project, fmt="usda", dest_dir=self.dest,
                                base_name=_BASE)


if __name__ == "__main__":
    unittest.main()
