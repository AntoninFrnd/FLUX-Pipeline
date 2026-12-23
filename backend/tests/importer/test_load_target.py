# "Ouvrir dans..." proposes what the pipeline loads (ADR 0019 point 5, layout ADR 0097).

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import tokens_store as tok
from features.importer.load_target import load_targets
from features.usd_assembler import component_auto as ca
from features.usd_assembler import shot_stage as ss
from features.usd_export import LightAsset, MeshData, SkeletonData, publish_light_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
_GEO = {"project": "proj", "type": "char", "name": "dingo", "step": "geo", "task": "modeling", "variant": "main"}
_SHOT_ANIM = {"is_shot": True, "project": "proj", "seq": "010", "shot": "0010", "step": "anim",
              "task": "dingo", "variant": "main"}


def _geo() -> LightAsset:
    return LightAsset(
        asset="tmp",
        skeleton=SkeletonData(joints=["Root"], bind_transforms=[_ID], rest_transforms=[_ID]),
        meshes=[MeshData(name="body", points=[(0, 0, 0), (1, 0, 0), (1, 1, 0)],
                         face_vertex_counts=[3], face_vertex_indices=[0, 1, 2])],
    )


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
        self.pub = publish_light_asset(_geo(), self.project, fmt="usda",
                                       dest_dir=layout.variant_dir(self.project, _GEO),
                                       base_name="proj_char_dingo_geo_modeling_main", user="adam")
        ca.add_proposed(self.project, "dingo", ["geo"])     # components are created by hand (ADR 0023)
        self.asset_live = ca.component_live(self.project, "dingo")

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.project).as_posix()

    def test_a_step_layer_proposes_the_asset_first(self) -> None:
        r = load_targets(self.project, self.pub["root"])
        self.assertEqual(r["what"], "layer")
        self.assertEqual([t["primary"] for t in r["targets"]], [True, False])
        self.assertEqual(r["targets"][0]["rel_path"],
                         "assets/char/dingo/usd/component/live/proj_char_dingo_component_live.usda")
        self.assertEqual(r["targets"][1]["label"], "Couche seule")

    def test_a_layer_version_proposes_the_asset_version_that_uses_it(self) -> None:
        cver = ca.component_versions(ca.component_dir(self.project, "dingo"),
                                     ca.component_base(self.project, "dingo"))[-1]
        r = load_targets(self.project, self.pub["version_root"])
        self.assertIn("geo v001", r["targets"][0]["label"])
        self.assertEqual(r["targets"][0]["rel_path"],
                         f"assets/char/dingo/usd/component/{cver}/proj_char_dingo_component_{cver}.usda")

    def test_the_asset_itself_opens_as_is(self) -> None:
        for entry in (self.asset_live, ca.latest_entry(ca.component_dir(self.project, "dingo"),
                                                       ca.component_base(self.project, "dingo"))):
            r = load_targets(self.project, entry)
            self.assertEqual((r["what"], len(r["targets"])), ("asset", 1), entry)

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
