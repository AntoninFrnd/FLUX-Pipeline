# ADR 0097: sequences / shots are bare numbers (010 / 0020) under shots/[{ep}/]; an existing
# label of another width is reused, never re-padded into a second folder.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import tokens_store as tok
from features.folder_manager import api as ssc
from flux_naming import tokens as naming_tokens
from flux_naming.naming import format_seq, format_shot, parse_filename


class SeqShotLabels(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tok.save_tokens(self.project, naming_tokens.build_default_tokens())
        for target in (mock.patch.object(ssc, "create_sequence_render_scene_async"),
                       mock.patch.object(ssc, "_write_shot_stage")):
            target.start()
            self.addCleanup(target.stop)

    def test_new_labels_are_padded_numbers(self) -> None:
        self.assertEqual((format_seq(10), format_shot(15)), ("010", "0015"))
        path = ssc.create_shot(self.project, 10, 20)
        self.assertEqual(path.relative_to(self.project).as_posix(), "shots/010/0020")
        tokens = tok.load_tokens(self.project)
        self.assertIsNone(tokens["seq"]["010"])
        self.assertIn("010/0020", tokens["shot"])

    def test_episode_adds_a_folder_level(self) -> None:
        path = ssc.create_shot(self.project, 10, 20, ep=1)
        self.assertEqual(path.relative_to(self.project).as_posix(), "shots/001/010/0020")
        tokens = tok.load_tokens(self.project)
        self.assertEqual((tokens["ep"], tokens["seq"]["010"]), (["001"], "001"))
        # The next shot of that sequence finds the episode from the seq token.
        self.assertEqual(ssc.create_shot(self.project, 10, 30).relative_to(self.project).as_posix(),
                         "shots/001/010/0030")
        with self.assertRaises(ValueError):
            ssc.create_shot(self.project, 10, 40, ep=2)

    def test_existing_labels_are_reused(self) -> None:
        tok.add_token(self.project, "seq", "01", None)
        tok.add_token(self.project, "shot", "01/010")
        self.assertEqual(ssc.seq_label_for(self.project, 1), "01")
        self.assertEqual(ssc.shot_label_for(self.project, "01", 10), "010")
        path = ssc.create_shot(self.project, 1, 15)
        self.assertEqual(path.relative_to(self.project).as_posix(), "shots/01/0015")
        self.assertEqual(ssc.list_shots(self.project, 1), ["01/0015", "01/010"])

    def test_production_names_win(self) -> None:
        ssc.update_sequence(self.project, 1, [{"number": 10, "label": "010"}], seq_label="01")
        self.assertTrue((self.project / "shots/01/010").is_dir())
        self.assertFalse((self.project / "shots/001").exists())

    def test_shot_publish_names_parse(self) -> None:
        parsed = parse_filename("proj_sq010_sh0015_anim_blocking_main_v003.abc")
        self.assertEqual((parsed["seq"], parsed["shot"], parsed["step"]), ("010", "0015", "anim"))


if __name__ == "__main__":
    unittest.main()
