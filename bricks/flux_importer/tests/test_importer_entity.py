"""Entity rules: normal form, publish base, token menus, path -> tokens, import format order."""

from __future__ import annotations

import unittest

from flux_importer.core.entity import (
    ENTITY_KEYS,
    entity_base,
    entity_key,
    import_menus,
    normalized_entity,
    path_to_tokens,
)
from flux_importer.core.import_formats import import_rank
from flux_naming.tokens import build_default_tokens

_ASSET = {"type": "char", "name": "cecile", "step": "rig", "task": "rigging"}


class Entity(unittest.TestCase):
    def test_normal_form_lowercases_and_defaults_the_variant(self):
        normalized = normalized_entity({"TYPE": "x", "type": " Char ", "name": "Cecile", "extra": 1})
        self.assertEqual(list(normalized), list(ENTITY_KEYS))
        self.assertEqual((normalized["type"], normalized["name"], normalized["variant"]), ("char", "cecile", "main"))
        self.assertEqual(entity_key(_ASSET), entity_key({**_ASSET, "variant": "MAIN", "name": "CECILE"}))

    def test_publish_base_of_an_asset_and_a_shot(self):
        self.assertEqual(entity_base("proj", _ASSET), "proj_char_cecile_rig_rigging_main")
        shot = {"seq": "010", "shot": "0020", "step": "light", "task": "lighting"}
        self.assertEqual(entity_base("proj", shot), "proj_sq010_sh0020_light_lighting_main")

    def test_menus_carry_the_tasks_of_every_step(self):
        tokens = build_default_tokens()
        menus = import_menus(tokens)
        self.assertEqual(menus["type"], tokens.get("type"))
        self.assertIn("rigging", menus["tasks"]["asset"]["rig"])
        self.assertIn("shot", menus["tasks"])


class PathToTokens(unittest.TestCase):
    def test_full_asset_path(self):
        tokens = path_to_tokens(["assets", "char", "cecile", "rig", "rigging", "main", "v003", "x_v003.usd"], [])
        self.assertEqual(tokens["name"], "cecile")
        self.assertEqual(tokens["variant"], "main")
        self.assertEqual(tokens["version"], "v003")

    def test_a_reserved_folder_ends_the_walk(self):
        self.assertEqual(path_to_tokens(["assets", "char", "cecile", "usd", "x.usda"], [])["step"], "")
        self.assertEqual(path_to_tokens(["shots", "010", "work", "houdini"], [])["shot"], "")
        self.assertEqual(path_to_tokens(["shots", "010", "work"], [])["seq"], "010")

    def test_episode_only_when_listed(self):
        with_episode = path_to_tokens(["shots", "001", "010", "0020", "light"], ["001"])
        self.assertEqual((with_episode["ep"], with_episode["seq"], with_episode["shot"]), ("001", "010", "0020"))
        without = path_to_tokens(["shots", "001", "010", "0020"], [])
        self.assertEqual((without["ep"], without["seq"], without["shot"]), ("", "001", "010"))

    def test_last_folder_is_a_version_not_a_variant(self):
        stops = path_to_tokens(["assets", "char", "cecile", "rig", "rigging", "last"], [])
        self.assertEqual(stops["variant"], "")
        reads = path_to_tokens(["assets", "char", "cecile", "rig", "rigging", "main", "last"], [])
        self.assertEqual(reads["version"], "last")

    def test_other_roots_read_nothing(self):
        self.assertEqual(path_to_tokens(["other", "char"], [])["type"], "")
        self.assertEqual(path_to_tokens([], [])["type"], "")


class ImportFormats(unittest.TestCase):
    def test_usd_first_unknown_then_dcc_scenes(self):
        ranks = [import_rank(ext) for ext in (".USD", ".abc", ".xyz", ".ma")]
        self.assertEqual(ranks, sorted(ranks))
        self.assertLess(import_rank(".xyz"), import_rank(".hip"))


if __name__ == "__main__":
    unittest.main()
