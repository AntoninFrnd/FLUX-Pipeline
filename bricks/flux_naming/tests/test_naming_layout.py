"""flux_naming: ADR 0097 filenames, layout template and tokens.json shape."""

import unittest
from pathlib import Path
from typing import ClassVar

from flux_naming import layout, naming, tokens


class TestFormat(unittest.TestCase):
    def test_format_token_lowercase_no_underscore(self):
        self.assertEqual(naming.format_token("Big Rock_01"), "bigRock01")
        self.assertEqual(naming.format_token("Jérôme"), "jerome")
        self.assertEqual(naming.format_token("  a__b  "), "aB")
        self.assertEqual(naming.format_token("CHAR"), "char")
        self.assertEqual(naming.format_token("old-tree"), "oldTree")
        self.assertEqual(naming.format_token("oldTree"), "oldTree")

    def test_project_token_is_the_formatted_folder_name(self):
        # D61: the file name project slot is format_token of the folder, never a plain lower().
        self.assertEqual(naming.project_token("C:/prod/My_Proj"), "myProj")
        self.assertEqual(naming.project_token("C:\\prod\\PROJ\\"), "proj")
        self.assertEqual(naming.project_token("flux"), "flux")

    def test_validate_token(self):
        self.assertIsNone(naming.validate_token("rigging"))
        self.assertIsNone(naming.validate_token("oldTree"))
        self.assertIsNone(naming.validate_token("010"))
        self.assertIsNotNone(naming.validate_token("RIG"))
        self.assertIsNotNone(naming.validate_token("old-tree"))
        self.assertIsNotNone(naming.validate_token("a_b"))
        self.assertIsNotNone(naming.validate_token(""))

    def test_is_token_folder(self):
        reserved = frozenset({"usd", "work"})
        self.assertTrue(naming.is_token_folder("fxFire", reserved))
        for name in ("My step", "usd", "v001", "live", "w001"):
            self.assertFalse(naming.is_token_folder(name, reserved), name)

    def test_numbers(self):
        self.assertEqual(naming.format_version(3), "v003")
        self.assertEqual(naming.parse_version("v012"), 12)
        self.assertIsNone(naming.parse_version("live"))
        self.assertEqual((naming.format_ep(10), naming.format_seq(10), naming.format_shot(20)), ("010", "010", "0020"))


class TestFilenames(unittest.TestCase):
    def test_asset_round_trip(self):
        f = naming.build_asset_filename("monprojet", "char", "jerome", "rig", "rigging", "main", "v003", "ma")
        self.assertEqual(f, "monprojet_char_jerome_rig_rigging_main_v003.ma")
        p = naming.parse_filename(f)
        self.assertEqual(
            (p["type"], p["name"], p["step"], p["task"], p["variant"], p["version"], p["extension"], p["is_shot"]),
            ("char", "jerome", "rig", "rigging", "main", "v003", "ma", False),
        )
        self.assertEqual(naming.build_filename(p, "ma"), f)

    def test_shot_with_episode(self):
        f = naming.build_shot_filename("monprojet", "010", "0020", "anim", "blocking", "main", "v003", "ma", ep="010")
        self.assertEqual(f, "monprojet_ep010_sq010_sh0020_anim_blocking_main_v003.ma")
        p = naming.parse_filename(f)
        self.assertEqual((p["ep"], p["seq"], p["shot"], p["step"], p["is_shot"]), ("010", "010", "0020", "anim", True))
        self.assertEqual(naming.build_filename(p, "ma"), f)

    def test_shot_without_episode_and_live(self):
        f = naming.build_shot_filename("p", "010", "0020", "light", "lighting")
        self.assertEqual(f, "p_sq010_sh0020_light_lighting_main_live")
        p = naming.parse_filename(f + ".bgeo.sc")
        self.assertEqual((p["ep"], p["version"], p["extension"]), ("", "live", "bgeo.sc"))

    def test_unparseable(self):
        for bad in (
            "CHAR_RIG_JEROME_null_LIVE.mb",
            "a_b_c.ma",
            "p_ep010_char_x_y_z_main.ma",
            "p_sq010_sh0020_anim_blocking.ma",
            # a proxy sibling (<base>.proxy.usda) is not a publish: "." is never in a value
            "p_char_a_geo_modeling_main.proxy.usda",
        ):
            self.assertIsNone(naming.parse_filename(bad), bad)
            self.assertIsNotNone(naming.validate_filename(bad))

    def test_base_name(self):
        self.assertEqual(naming.get_base_name("p_char_a_rig_rigging_main_v003.ma"), "p_char_a_rig_rigging_main")
        self.assertEqual(
            naming.strip_version("p_char_a_rig_rigging_main_live.bgeo.sc"), "p_char_a_rig_rigging_main.bgeo.sc"
        )

    def test_published_file_of_one_element_reads_like_its_version(self):
        base = "demo_sq010_sh0100_anim_blocking_main_v001"
        for name in (f"{base}_hero01.usd", f"{base}.usd"):
            self.assertEqual(naming.parse_published_filename(name), naming.parse_filename(f"{base}.usd"))
        self.assertIsNone(naming.parse_published_filename("notes_v001_hero01.usd"))


class TestLayout(unittest.TestCase):
    root = Path("/proj/monprojet")

    def test_asset_paths(self):
        t = naming.parse_filename("monprojet_char_jerome_rig_rigging_main_v003.ma")
        self.assertEqual(
            layout.file_path(self.root, t).as_posix(),
            "/proj/monprojet/assets/char/jerome/rig/rigging/main/v003/monprojet_char_jerome_rig_rigging_main_v003.ma",
        )
        self.assertEqual(
            layout.live_dir(self.root, t).as_posix(), "/proj/monprojet/assets/char/jerome/rig/rigging/main/live"
        )
        self.assertEqual(
            layout.file_path(self.root, t, version="live").name, "monprojet_char_jerome_rig_rigging_main_live.ma"
        )
        self.assertEqual(
            layout.asset_usd_dir(self.root, "char", "jerome").as_posix(), "/proj/monprojet/assets/char/jerome/usd"
        )

    def test_shot_paths(self):
        t = naming.parse_filename("monprojet_ep010_sq010_sh0020_anim_blocking_main_v003.ma")
        self.assertEqual(
            layout.version_dir(self.root, t).as_posix(), "/proj/monprojet/shots/010/010/0020/anim/blocking/main/v003"
        )
        t = naming.parse_filename("monprojet_sq010_sh0020_anim_blocking_main_v003.ma")
        self.assertEqual(layout.shot_root(self.root, t["seq"], t["shot"]).as_posix(), "/proj/monprojet/shots/010/0020")


class TestUsdProducts(unittest.TestCase):
    root = Path("/proj/bricks")
    asset: ClassVar[dict[str, str]] = {"project": "bricks", "type": "set", "name": "forest"}
    shot: ClassVar[dict[str, str]] = {"project": "bricks", "seq": "010", "shot": "0010"}
    seq_ep: ClassVar[dict[str, str]] = {"project": "bricks", "seq": "010", "ep": "001"}

    def test_paths(self):
        self.assertEqual(
            layout.product_file(self.root, self.asset, "layout", "v002").as_posix(),
            "/proj/bricks/assets/set/forest/usd/layout/v002/bricks_set_forest_layout_v002.usda",
        )
        self.assertEqual(
            layout.product_file(self.root, self.shot, "stage").as_posix(),
            "/proj/bricks/shots/010/0010/usd/stage/live/bricks_sq010_sh0010_stage_live.usda",
        )
        self.assertEqual(
            layout.product_dir(self.root, self.seq_ep, "light").as_posix(), "/proj/bricks/shots/001/010/usd/light"
        )

    def test_assembled_file_is_named_after_its_entity(self):
        hero = {"project": "bricks", "type": "char", "name": "hero"}
        shot_ep = {**self.shot, "ep": "001"}
        for entity, expected in (
            (hero, "assets/char/hero/usd/asset_hero.usda"),
            (self.asset, "assets/set/forest/usd/set_forest.usda"),
            (self.shot, "shots/010/0010/usd/shot_010_0010.usda"),
            (shot_ep, "shots/001/010/0010/usd/shot_001_010_0010.usda"),
        ):
            self.assertEqual(layout.usd_entry_file(self.root, entity).relative_to(self.root).as_posix(), expected)

    def test_parse_round_trip(self):
        for toks in (self.asset, self.shot, self.seq_ep):
            name = naming.build_product_filename(toks, "stage", "v003")
            p = naming.parse_product_filename(name)
            self.assertEqual(p["product"], "stage")
            self.assertEqual(p["version"], "v003")
            for k, v in toks.items():
                self.assertEqual(p[k], v)

    def test_publish_name_is_not_a_product(self):
        self.assertIsNone(naming.parse_product_filename("bricks_char_utah_geo_modeling_main_v001.usda"))
        self.assertIsNone(naming.parse_filename("bricks_set_forest_layout_v002.usda"))


class TestTokensDoc(unittest.TestCase):
    def test_defaults(self):
        t = tokens.build_default_tokens()
        self.assertIn("char", t["type"])
        self.assertEqual(tokens.default_task(t, "rig"), "rigging")
        self.assertEqual(tokens.default_task(t, "anim"), "animation")
        self.assertEqual(tokens.default_task(t, "anim", is_shot=True), "blocking")
        self.assertEqual(tokens.default_task(t, "unknown"), "unknown")

    def test_normalize(self):
        self.assertIsNone(tokens.normalize_tokens({"CLASS": {}}))
        raw = {
            "type": ["veh"],
            "step": ["mocap"],
            "name": {"jerome": "char"},
            "seq": {"010": None},
            "shot": {"010/0020": {}},
        }
        t = tokens.normalize_tokens(raw)
        self.assertEqual(t["type"][0], "veh")
        self.assertIn("char", t["type"])
        self.assertEqual(t["task"]["mocap"], {"default": "mocap", "values": ["mocap"]})
        self.assertEqual(tokens.type_of_name(t, "jerome"), "char")
        self.assertEqual(tokens.names_of_type(t, "char"), ["jerome"])
        self.assertEqual(tokens.shots_of_seq(t, "010"), ["0020"])
        self.assertIsNone(tokens.ep_of_seq(t, "010"))


if __name__ == "__main__":
    unittest.main()
