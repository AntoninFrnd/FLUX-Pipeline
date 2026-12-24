# The sequence light rig is the product light of the sequence
# (shots/[ep/]seq/usd/light/vNNN + live/, layout ADR 0097): every shot stage of the
# sequence sublayers its live/.

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pxr import Sdf, Usd, UsdLux

from core import tokens_store as tok
from core.publish_store import live_pointer as lp
from core.publish_store.publish_layout import flat_version_path, reserve_version
from features.usd_assembler import shot_light as sl
from features.usd_assembler import shot_stage as ss
from flux_naming import layout
from flux_naming import tokens as naming_tokens
from flux_naming.constants import PRODUCT_LIGHT
from flux_naming.naming import build_product_filename, get_base_name


def _publish_rig(project: Path, seq: str) -> Path:
    """A one-light rig published as the sequence light product; returns its live/ file."""
    tokens = {"project": "proj", "ep": "", "seq": seq}
    folder = layout.product_dir(project, tokens, PRODUCT_LIGHT)
    base = get_base_name(build_product_filename(tokens, PRODUCT_LIGHT))
    version = reserve_version(folder, base, sl.LIGHT_EXT)
    root = flat_version_path(folder, base, version, sl.LIGHT_EXT)
    root.parent.mkdir(parents=True, exist_ok=True)
    stage = Usd.Stage.CreateNew(str(root))
    UsdLux.DomeLight.Define(stage, "/World/Lighting/dome")
    stage.GetRootLayer().Save()
    lp.write_live(folder, base, sl.LIGHT_EXT, root, version, lp.MODE_LAYER)
    return sl.seq_light_live(project, seq)


class SequenceLight(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["seq"]["010"] = None
        tok.save_tokens(self.project, tokens)

    def test_shot_stages_of_the_sequence_sublayer_the_rig(self) -> None:
        tok.add_token(self.project, "shot", "010/0010")
        prod = {"version": 1, "assets": [], "asset_groups": [],
                "sequences": [{"id": "s", "name": "010", "assets": []}],
                "shots": [{"id": "h", "seq_id": "s", "name": "0010", "assets": []}]}
        (self.project / "production.json").write_text(json.dumps(prod), encoding="utf-8")
        self.assertEqual(ss.write_stage(self.project, "010", "0010", production=prod)["version"], "v001")

        live = _publish_rig(self.project, "010")
        self.assertEqual(live, self.project / "shots/010/usd/light/live/proj_sq010_light_live.usda")
        self.assertEqual(ss.write_stage(self.project, "010", "0010", production=prod)["version"], "v002")

        entry = Sdf.Layer.FindOrOpen(str(ss.version_entry(self.project, "010", "0010", "v002")))
        self.assertTrue(entry.subLayerPaths[-1].endswith("usd/light/live/proj_sq010_light_live.usda"))
        stage = Usd.Stage.Open(str(ss.live_file(self.project, "010", "0010")))
        self.assertTrue(stage.GetPrimAtPath("/World/Lighting/dome"))


if __name__ == "__main__":
    unittest.main()
