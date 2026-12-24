# 2026-09-26: the ANIM preset keeps the motion exact while dropping samples, holds
# keys in step mode and finds the root motion whatever the rig calls it. Pure python (contract.py), Maya runs the same code.

from __future__ import annotations

import math
import unittest

from features.usd_export.contract import (
    AnimData, hold_keys, quat_angle, quat_slerp, reduce_samples, translation_roots,
)

_Q0 = (0.0, 0.0, 0.0, 1.0)


def _qy(deg: float) -> tuple:
    h = math.radians(deg) / 2.0
    return (0.0, math.sin(h), 0.0, math.cos(h))


def _anim(rots: list, times=None) -> AnimData:
    n = len(rots)
    return AnimData(joints=["Root/Hip"], times=times or [1001.0 + i for i in range(n)],
                    translations=[[(0.0, 0.0, 0.0)]], rotations=[[r] for r in rots],
                    scales=[[(1.0, 1.0, 1.0)]], translations_static=True, scales_static=True)


def _value_at(anim: AnimData, t: float) -> tuple:
    """What a USD consumer reads at *t*: slerp between the bracketing samples."""
    times = anim.times
    if t <= times[0]:
        return anim.rotations[0][0]
    for i in range(1, len(times)):
        if t <= times[i]:
            u = (t - times[i - 1]) / (times[i] - times[i - 1])
            return quat_slerp(anim.rotations[i - 1][0], anim.rotations[i][0], u)
    return anim.rotations[-1][0]


class ReduceSamples(unittest.TestCase):
    def test_a_linear_ramp_keeps_its_ends(self) -> None:
        anim = _anim([_qy(d) for d in range(0, 50, 5)])
        out = reduce_samples(anim)
        self.assertEqual(out.times, [1001.0, 1010.0])

    def test_every_source_frame_is_unchanged(self) -> None:
        # Ease in / out: a curve, a hold, then a curve again.
        rots = [_qy(d) for d in (0, 1, 4, 9, 16, 16, 16, 16, 20, 30, 45)]
        anim = _anim(rots)
        out = reduce_samples(anim)
        self.assertLess(len(out.times), len(anim.times))
        for t, q in zip(anim.times, anim.rotations):
            self.assertLess(quat_angle(_value_at(out, t), q[0]), 1e-3, t)

    def test_a_hold_keeps_its_last_frame(self) -> None:
        # Without 1004 kept, 1002..1004 would slide towards the next pose.
        anim = _anim([_qy(0), _qy(0), _qy(0), _qy(0), _qy(40)])
        out = reduce_samples(anim)
        self.assertEqual(out.times, [1001.0, 1004.0, 1005.0])


class HoldKeys(unittest.TestCase):
    def test_each_key_holds_until_the_next(self) -> None:
        anim = _anim([_qy(d) for d in (0, 10, 20, 30, 40, 50)])
        held = hold_keys(anim, [1001.0, 1004.0])
        self.assertEqual(held.interpolation, "held")
        got = [round(math.degrees(quat_angle(_Q0, r[0]))) for r in held.rotations]
        self.assertEqual(got, [0, 0, 0, 30, 30, 30])
        # Reduced, it still reads the same at every frame.
        out = reduce_samples(held)
        self.assertEqual(out.times, [1001.0, 1003.0, 1004.0, 1006.0])


class TranslationRoots(unittest.TestCase):
    def test_the_highest_moving_joint_wins_whatever_its_name(self) -> None:
        tokens = ["Root", "Root/Sk_Cog", "Root/Sk_Cog/Spine", "Root/Sk_Cog/Leg/Knee"]
        self.assertEqual(translation_roots(tokens, ["Root/Sk_Cog", "Root/Sk_Cog/Leg/Knee"]),
                         ["Root/Sk_Cog"])
        self.assertEqual(translation_roots(tokens, []), [])


if __name__ == "__main__":
    unittest.main()
