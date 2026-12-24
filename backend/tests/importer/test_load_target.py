# "Ouvrir dans..." proposes what the pipeline loads (ADR 0019 point 5, layout ADR 0097).

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import tokens_store as tok
from features.importer.load_target import load_targets
from features.usd_assembler import shot_stage as ss
from flux_naming import layout
from flux_naming import tokens as naming_tokens
from tests.usd_assembler._assets import component_of, model_text, publish_asset

_SHOT_ANIM = {"is_shot": True, "project": "proj", "seq": "010", "shot": "0010", "step": "anim",
              "task": "dingo", "variant": "main"}


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#usda 1.0\n", encoding="utf-8")
    return path


class LoadTargets(unittest.TestCase):
    def setUp(self) -> None:
        env = mock.patch.dict(os.environ, {"FLUX_PROXY_USD": "0"})
        env.start()
        self.addCleanup(env.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["name"]["dingo"] = "char"
        tokens["seq"]["010"] = None
        tokens["shot"]["010/0010"] = {}
        tok.save_tokens(self.project, tokens)
        self.pub = publish_asset(self.project, "dingo", "geo", model_text("dingo"))
        self.asset_live = component_of(self.project, "dingo")

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.project).as_posix()

    def test_a_step_layer_proposes_the_asset_first(self) -> None:
        r = load_targets(self.project, self.pub)
        self.assertEqual(r["what"], "layer")
        self.assertEqual([t["primary"] for t in r["targets"]], [True, False])
        self.assertEqual(r["targets"][0]["rel_path"],
                         "assets/char/dingo/usd/component/main/proj_char_dingo_component_main.usda")
        self.assertEqual(r["targets"][1]["label"], "Couche seule")

    def test_an_older_version_of_a_step_proposes_the_same_asset(self) -> None:
        publish_asset(self.project, "dingo", "geo", model_text("dingo"))
        older = next((self.pub.parents[1] / "v001").glob("*.usd"))
        r = load_targets(self.project, older)
        self.assertEqual([t["rel_path"] for t in r["targets"]], [self._rel(self.asset_live), self._rel(older)])

    def test_the_asset_itself_opens_as_is(self) -> None:
        r = load_targets(self.project, self.asset_live)
        self.assertEqual((r["what"], len(r["targets"])), ("asset", 1))

    def test_a_shot_layer_proposes_the_shot_stage(self) -> None:
        anim = _touch(layout.variant_dir(self.project, _SHOT_ANIM) / "v001"
                      / "proj_sq010_sh0010_anim_dingo_main_v001.usda")
        self.assertEqual(load_targets(self.project, anim)["what"], "file")    # no stage yet
        stage = _touch(ss.live_file(self.project, "010", "0010"))
        r = load_targets(self.project, anim)
        self.assertEqual([(t["what"], t["rel_path"]) for t in r["targets"]],
                         [("shot", self._rel(stage)), ("layer", self._rel(anim))])
        r = load_targets(self.project, stage)
        self.assertEqual((r["what"], r["targets"][0]["label"]), ("shot", "Shot 010 0010"))

    def test_a_product_name_outside_its_folder_is_a_plain_file(self) -> None:
        stray = _touch(self.project / "tmp" / self.asset_live.name)
        self.assertEqual(load_targets(self.project, stray)["what"], "file")
        self.assertEqual(load_targets(self.project, _touch(self.project / "notes.usda"))["what"], "file")


if __name__ == "__main__":
    unittest.main()
