# resolve_publish_path on the ADR 0097 template: asset and shot folders, optional episode,
# and refused names explained in readable words (French, shown in the UI).

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import tokens_store as tok
from core.publish_store.resolve import explain_unresolved_publish, resolve_publish_path
from flux_naming import tokens as naming_tokens


class ResolvePublishPath(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tok.save_tokens(self.project, naming_tokens.build_default_tokens())

    def test_asset_variant_folder(self) -> None:
        self.assertEqual(resolve_publish_path(self.project, "proj_char_hero_rig_rigging_main_v001.ma"),
                         self.project / "assets" / "char" / "hero" / "rig" / "rigging" / "main")

    def test_render_is_a_default_shot_step(self) -> None:
        self.assertEqual(resolve_publish_path(self.project, "proj_sq010_sh0010_render_render_main_v001.exr"),
                         self.project / "shots" / "010" / "0010" / "render" / "render" / "main")

    def test_episode_adds_a_folder(self) -> None:
        self.assertEqual(
            resolve_publish_path(self.project, "proj_ep001_sq010_sh0020_comp_comp_beauty_live.nk"),
            self.project / "shots" / "001" / "010" / "0020" / "comp" / "comp" / "beauty")

    def test_unknown_shot_step_is_explained(self) -> None:
        name = "proj_sq010_sh0020_paintover_paint_main_v001.png"
        self.assertIsNone(resolve_publish_path(self.project, name))
        reason = explain_unresolved_publish(self.project, name)
        self.assertIn("paintover", reason)
        self.assertIn("step_shot", reason)

    def test_other_project_is_refused(self) -> None:
        name = "other_char_hero_rig_rigging_main_v001.ma"
        self.assertIsNone(resolve_publish_path(self.project, name))
        self.assertIn("other", explain_unresolved_publish(self.project, name))

    def test_name_bound_to_another_type_is_refused(self) -> None:
        tok.add_token(self.project, "name", "hero", "char")
        name = "proj_props_hero_geo_modeling_main_v001.abc"
        self.assertIsNone(resolve_publish_path(self.project, name))
        self.assertIn("char", explain_unresolved_publish(self.project, name))

    def test_unparseable_name(self) -> None:
        self.assertIsNone(resolve_publish_path(self.project, "CHAR_RIG_HERO_null_v001.ma"))
        self.assertIn("non conforme", explain_unresolved_publish(self.project, "CHAR_RIG_HERO.ma"))


if __name__ == "__main__":
    unittest.main()
