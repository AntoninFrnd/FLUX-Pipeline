# FLUX Lighting (2026-09-25, layout ADR 0097): the sequence light rig is the product light
# of the sequence (shots/[ep/]seq/usd/light/vNNN + last/, never in place), every shot
# stage of the sequence sublayers its last/, and editing the published rig (overs on top
# of it) keeps its lights (flattened).

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from pxr import Sdf, Usd, UsdLux

from core import tokens_store as tok
from features.usd_assembler import shot_light as sl
from flux_naming import tokens as naming_tokens


def _lights(path: Path, *, over_of: Path | None = None, intensity: float = 3.0) -> Path:
    layer = Sdf.Layer.CreateNew(str(path))
    if over_of is None:
        stage = Usd.Stage.Open(layer)
        UsdLux.DistantLight.Define(stage, "/World/Lighting/key").CreateIntensityAttr(intensity)
        UsdLux.DomeLight.Define(stage, "/World/Lighting/dome")
    else:
        layer.subLayerPaths = [str(over_of).replace("\\", "/")]
        stage = Usd.Stage.Open(layer)
        stage.OverridePrim("/World/Lighting/key").GetAttribute("inputs:intensity").Set(intensity)
    layer.Save()
    return path


class SequenceLight(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["seq"]["010"] = None
        tok.save_tokens(self.project, tokens)

    def test_publish_is_versioned_under_the_sequence_usd_folder(self) -> None:
        res = sl.publish_sequence_light(_lights(Path(self._tmp.name) / "a.usda"), self.project, "010", user="adam")
        self.assertEqual((res["base"], res["version"]), ("proj_sq010_light", "v001"))
        self.assertEqual(res["root"], self.project / "shots/010/usd/light/v001/proj_sq010_light_v001.usda")
        last = sl.seq_light_last(self.project, "010")
        self.assertEqual(last, self.project / "shots/010/usd/light/last/proj_sq010_light_last.usda")
        stage = Usd.Stage.Open(str(last))
        self.assertTrue(stage.GetPrimAtPath("/World/Lighting/key"))
        seqs = sl.list_sequences(self.project)
        self.assertEqual((seqs[0]["seq"], seqs[0]["versions"]), ("010", ["v001"]))

    def test_shot_stages_of_the_sequence_sublayer_the_rig(self) -> None:
        from features.usd_assembler import shot_stage as ss

        tok.add_token(self.project, "shot", "010/0010")
        prod = {"version": 1, "assets": [], "asset_groups": [],
                "sequences": [{"id": "s", "name": "010", "assets": []}],
                "shots": [{"id": "h", "seq_id": "s", "name": "0010", "assets": []}]}
        (self.project / "production.json").write_text(__import__("json").dumps(prod), encoding="utf-8")
        self.assertEqual(ss.write_stage(self.project, "010", "0010", production=prod)["version"], "v001")
        res = sl.publish_sequence_light(_lights(Path(self._tmp.name) / "a.usda"), self.project, "010")
        self.assertEqual(res["stages"], {"0010": "v002"})
        entry = Sdf.Layer.FindOrOpen(str(ss.version_entry(self.project, "010", "0010", "v002")))
        self.assertTrue(entry.subLayerPaths[-1].endswith("usd/light/last/proj_sq010_light_last.usda"))
        stage = Usd.Stage.Open(str(ss.last_file(self.project, "010", "0010")))
        self.assertTrue(stage.GetPrimAtPath("/World/Lighting/dome"))

    def test_editing_the_published_rig_keeps_its_lights(self) -> None:
        sl.publish_sequence_light(_lights(Path(self._tmp.name) / "a.usda"), self.project, "010")
        last = sl.seq_light_last(self.project, "010")
        res = sl.publish_sequence_light(_lights(Path(self._tmp.name) / "b.usda", over_of=last, intensity=7.0),
                                        self.project, "010")
        self.assertEqual(res["version"], "v002")
        stage = Usd.Stage.Open(str(res["root"]))
        self.assertTrue(stage.GetPrimAtPath("/World/Lighting/dome"))
        self.assertEqual(stage.GetPrimAtPath("/World/Lighting/key").GetAttribute("inputs:intensity").Get(), 7.0)
        published = Sdf.Layer.FindOrOpen(str(res["root"]))
        self.assertEqual(list(published.subLayerPaths), [])            # flat, standalone

    def test_editing_the_rig_through_a_folder_alias_keeps_its_lights(self) -> None:
        # The same project has several spellings (junction, short 8.3 name): the rig must be
        # recognised whichever one the scene was saved with.
        alias = Path(self._tmp.name) / "alias"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(alias), str(self.project)], check=True, capture_output=True)
        sl.publish_sequence_light(_lights(Path(self._tmp.name) / "a.usda"), self.project, "010")
        last = alias / sl.seq_light_last(self.project, "010").relative_to(self.project)

        edited = _lights(Path(self._tmp.name) / "b.usda", over_of=last, intensity=7.0)
        res = sl.publish_sequence_light(edited, self.project, "010")

        stage = Usd.Stage.Open(str(res["root"]))
        self.assertTrue(stage.GetPrimAtPath("/World/Lighting/dome"))
        self.assertEqual(res["warnings"], [])

    def test_nothing_to_publish_is_refused(self) -> None:
        empty = Path(self._tmp.name) / "empty.usda"
        Sdf.Layer.CreateNew(str(empty)).Save()
        with self.assertRaises(ValueError):
            sl.publish_sequence_light(empty, self.project, "010")


if __name__ == "__main__":
    unittest.main()
