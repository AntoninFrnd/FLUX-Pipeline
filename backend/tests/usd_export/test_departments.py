# ADR 0019: one department table, shared by the backend and the Publisher; keys are the
# asset step tokens (ADR 0097).

from __future__ import annotations

import unittest

from features.usd_export import departments as dp


class DepartmentTable(unittest.TestCase):
    def test_publisher_table_matches_the_backend_rules(self) -> None:
        table = dp.publisher_table()
        self.assertEqual(sorted(table), ["anim", "geo", "groom", "rig", "shading"])
        for step, info in table.items():
            self.assertEqual(info["department"], dp.ASSET_DEPARTMENTS.get(step, "clip"))
            self.assertEqual(sorted(info["include"]), ["anim", "geo", "skel", "uv", "weights"])
            self.assertTrue(info["what"])
        # The software exports the departments of an asset, FLUX extracts a clip itself.
        self.assertEqual({s: i["writer"] for s, i in table.items()},
                         {"geo": "native", "rig": "native", "groom": "native", "anim": "light", "shading": "native"})
        # A clip is not an asset department; every asset department has an order.
        self.assertEqual(table["anim"]["department"], "clip")
        # The Publisher shows the presets model / rig / anim / look (2026-09-26).
        self.assertEqual({s: i["label"] for s, i in table.items()},
                         {"geo": "model", "rig": "rig", "groom": "groom", "anim": "anim", "shading": "look"})
        # ADR 0034: geo is geometry only, rig carries the skeleton and the weights.
        self.assertFalse(table["geo"]["include"]["skel"] or table["geo"]["include"]["weights"])
        self.assertTrue(table["rig"]["include"]["skel"] and table["rig"]["include"]["weights"])
        for dept in dp.ASSET_DEPARTMENTS.values():
            self.assertIn(dept, dp.DEPARTMENT_ORDER)


class Contribution(unittest.TestCase):
    def test_asset_clip_and_shot(self) -> None:
        self.assertEqual(dp.contribution("proj_char_utah_geo_modeling_main"),
                         {"kind": "asset", "department": "model", "name": "utah",
                          "step": "geo", "task": "modeling", "variant": "main"})
        self.assertEqual(dp.contribution("proj_char_utah_anim_animation_walk")["kind"], "clip")
        cam = dp.contribution("proj_sq010_sh0010_layout_layout_main")
        self.assertEqual((cam["name"], dp.is_motion_only(cam)), (None, False))
        self.assertIsNone(dp.contribution("CHAR_GEO_UTAH_null"))

    def test_light_export_refuses_other_steps(self) -> None:
        from features.usd_export import LightAsset, SkeletonData

        asset = LightAsset(asset="x", skeleton=SkeletonData([], [], []))
        for base, step in (("proj_char_utah_shading_lookdev_main", "shading"),
                           ("proj_char_utah_geo_modeling_main", "geo"), ("proj_sq010_sh0010_fx_fx_main", "fx"),
                           ("proj_sq010_sh0010_anim_dingo_main", "anim")):
            with self.assertRaisesRegex(ValueError, f"step {step} non publiable"):
                dp.restrict_light_asset(asset, dp.contribution(base))


if __name__ == "__main__":
    unittest.main()
