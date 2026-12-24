# 2026-10-13: "Copy Path Relative" of the Folder Manager builds the path on the
# scene variables the FLUX Work HDA sets in Houdini ($PROD, $SEQ, $SHOT, $ASSET).
# ADR 0097 layout: shots/[ep/]seq/shot/..., assets/char/<name>/...

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import tokens_store as tok
from features.folder_manager.api import relative_path
from flux_naming import tokens as naming_tokens

ROOT = "$FLUX/DOSSIER_PROJETS/$PROD"


class RelativePath(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tok.save_tokens(self.project, naming_tokens.build_default_tokens())
        tok.add_token(self.project, "ep", "ep01")
        tok.add_token(self.project, "seq", "seq0010")
        tok.add_token(self.project, "seq", "seq0020", "ep01")
        tok.add_token(self.project, "shot", "seq0010/sh0020")
        tok.add_token(self.project, "shot", "seq0020/sh0010")
        tok.add_token(self.project, "name", "mechant", "char")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _rel(self, rel: str) -> str:
        return relative_path(self.project, "proj", rel)

    def test_project_root(self) -> None:
        self.assertEqual(self._rel(""), ROOT)

    def test_shot_folder_and_file(self) -> None:
        self.assertEqual(self._rel("shots/seq0010/sh0020/fx"), f"{ROOT}/shots/$SEQ/$SHOT/fx")
        self.assertEqual(self._rel("shots/seq0010/sh0020/fx/sim/main/v001/proj_seq0010_sh0020_fx_v001.bgeo"),
                         f"{ROOT}/shots/$SEQ/$SHOT/fx/sim/main/v001/${{PROD}}_${{SEQ}}_${{SHOT}}_fx_v001.bgeo")

    def test_episode_segment_stays(self) -> None:
        self.assertEqual(self._rel("shots/ep01/seq0020/sh0010/light"),
                         f"{ROOT}/shots/ep01/$SEQ/$SHOT/light")

    def test_sequence_only_and_unknown_shot(self) -> None:
        self.assertEqual(self._rel("shots/seq0010/sh9999"), f"{ROOT}/shots/$SEQ/sh9999")

    def test_seq_outside_shots_is_not_a_variable(self) -> None:
        self.assertEqual(self._rel("render/seq0010"), f"{ROOT}/render/seq0010")

    def test_character(self) -> None:
        self.assertEqual(self._rel("assets/char/mechant/rig/rigging/main/live/x_mechant_rig.usd"),
                         f"{ROOT}/assets/char/$ASSET/rig/rigging/main/live/x_${{ASSET}}_rig.usd")

    def test_prop_keeps_its_name(self) -> None:
        self.assertEqual(self._rel("assets/props/chaise"), f"{ROOT}/assets/props/chaise")

    def test_value_needs_boundaries(self) -> None:
        self.assertEqual(self._rel("shots/seq0010/notes_seq00100.txt"),
                         f"{ROOT}/shots/$SEQ/notes_seq00100.txt")


if __name__ == "__main__":
    unittest.main()
