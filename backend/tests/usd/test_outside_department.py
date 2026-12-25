"""What a version says it touches outside its department, from the publish to the log that both pages read."""

from __future__ import annotations

import unittest
from pathlib import Path

from core.publish_store import modif_log
from features.usd.outside_department import find_outside_edits
from features.usd.shot_assembly import assemble_shot

from tests.usd._shot_project import SHOT, ShotProjectTestCase, layer, moved

HERO = "/assets/char/hero01"
KEY = 'def Scope "lights" {\n%s "key" {\nfloat inputs:intensity = 1\n}\n}'


class OutsideEditsTests(ShotProjectTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.publish_asset("hero")
        self.set_planning(shot_assets=["char/hero"])

    def outside(self, content: str, step: str, task: str) -> list[str]:
        """What a publish of *content* says, once the shot is assembled."""
        self.publish_shot(content, step, task)
        assemble_shot(self.project, *SHOT)
        base = f"demo_sq010_sh0020_{step}_{task}_main"
        folder = self.project / "shots" / "010" / "0020" / step / task / "main"
        versions = sorted(folder.glob("v*/*.usd"))
        return find_outside_edits(folder, base, Path(versions[-1]))

    def test_a_light_belongs_to_the_lighting_only(self) -> None:
        light = layer(KEY % "def SphereLight", "light")
        self.assertEqual(self.outside(light, "light", "lighting"), [])
        self.assertEqual(self.outside(light, "fx", "fx"), ["light"])
        self.assertEqual(self.outside(light, "render", "render"), ["light"])

    def test_an_edit_without_a_type_is_known_from_the_shot(self) -> None:
        self.publish_shot(layer(KEY % "def SphereLight", "light"), "light", "lighting")
        self.assertEqual(self.outside(layer(KEY % "over", "render"), "render", "render"), ["light"])

    def test_moving_a_character_belongs_to_the_animation_not_to_the_lighting(self) -> None:
        self.assertEqual(self.outside(moved(HERO, 3), "layout", "layout"), [])
        self.assertEqual(self.outside(moved(HERO, 3), "light", "lighting"), ["placement"])


class LogTests(ShotProjectTestCase):
    def test_the_mark_joins_the_note_written_before_or_after_it(self) -> None:
        folder = self.project
        modif_log.append_log(folder, "base", "v001", "first", "lea")
        modif_log.mark_outside(folder, "base", "v001", ["light"])
        modif_log.mark_outside(folder, "base", "v002", ["camera"])
        modif_log.append_log(folder, "base", "v002", "second", "lea")
        modif_log.append_log(folder, "base", "v003", "third", "lea")

        notes = {note["modification"]: note.get("outside") for note in modif_log.read_logs(folder)}
        self.assertEqual(notes, {"first": ["light"], "second": ["camera"], "third": None})


if __name__ == "__main__":
    unittest.main()
