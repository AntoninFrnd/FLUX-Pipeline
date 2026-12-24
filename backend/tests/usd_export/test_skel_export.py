# test_skel_export.py — deterministic tests for the light export core.

from __future__ import annotations

import tempfile
import unittest

from pxr import Usd, UsdSkel

from features.usd_export import AnimData, LightAsset, SkeletonData
from features.usd_export.contract import filter_animated_joints
from features.usd_export.skel_export import author_motion_only

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
_MOVED = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 5, 0, 0, 1)   # translated


class FilterAnimatedJoints(unittest.TestCase):
    def test_only_moving_joint_kept(self):
        joints = ["Root", "Root/Hip"]
        per_time = [[_ID, _ID], [_ID, _MOVED]]   # Hip moves, Root static
        self.assertEqual(filter_animated_joints(joints, per_time), ["Root/Hip"])

    def test_single_frame_is_static(self):
        self.assertEqual(filter_animated_joints(["A"], [[_ID]]), [])


class MotionOnly(unittest.TestCase):
    def test_static_translations_are_a_default_value(self):
        anim = AnimData(joints=["Root/Hip"], times=[1.0, 5.0],
                        translations=[[(0, 2, 0)]], rotations=[[(0, 0, 0, 1)], [(0, 1, 0, 0)]],
                        scales=[[(1, 1, 1)]], translations_static=True, scales_static=True,
                        interpolation="held")
        asset = LightAsset(asset="hero", skeleton=SkeletonData([], [], []), anim=anim)
        with tempfile.TemporaryDirectory() as d:
            stage = Usd.Stage.Open(str(author_motion_only(asset, d, fmt="usda")["root"]))
            uanim = UsdSkel.Animation(stage.GetPrimAtPath("/hero/skel/Anim"))
            self.assertEqual(list(uanim.GetJointsAttr().Get()), ["Root/Hip"])
            self.assertEqual(uanim.GetTranslationsAttr().GetNumTimeSamples(), 0)
            self.assertEqual(tuple(uanim.GetTranslationsAttr().Get()[0]), (0, 2, 0))
            self.assertEqual(uanim.GetRotationsAttr().GetTimeSamples(), [1.0, 5.0])
            self.assertEqual(uanim.GetPrim().GetCustomDataByKey("flux:interpolation"), "held")


if __name__ == "__main__":
    unittest.main()
