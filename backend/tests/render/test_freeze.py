# Farm freeze through the door: LAST -> vNNN read from the publish store, dependency audit, render folders
# (ADR 0009 / 0017).
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.publish_store import last_pointer as lp
from features.render import api as freeze
from flux_render.services.freeze import is_last_pointer

_LEAF = '#usda 1.0\n(\n    defaultPrim = "A"\n)\ndef Xform "A" {}\n'


def _layer(sublayers):
    subs = ", ".join(f"@{s}@" for s in sublayers)
    return f"#usda 1.0\n(\n    subLayers = [{subs}]\n)\n"


class FreezeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        version = lp.version_file(self.root, "asset", 1, ".usda")
        version.parent.mkdir()
        version.write_text(_LEAF, encoding="utf-8")
        self.last = lp.write_last(self.root, "asset", ".usda", version, 1, lp.MODE_LAYER, user="t")
        self.version = version

    def tearDown(self):
        self._tmp.cleanup()

    def test_resolve_last(self):
        self.assertEqual(Path(freeze.freeze_usd(self.last)["usd"]).resolve(), self.version.resolve())
        self.assertEqual(Path(freeze.freeze_usd(self.version)["usd"]), self.version)

    def test_last_pointer_is_the_last_folder_and_suffix(self):
        self.assertEqual(self.last, self.root / "last" / "asset_last.usda")
        self.assertTrue(is_last_pointer(self.last))
        self.assertFalse(is_last_pointer(self.root / "v001" / "asset_last.usda"))
        self.assertFalse(is_last_pointer(self.root / "last" / "asset_v001.usda"))

    def test_freeze_usd_picks_version(self):
        out = freeze.freeze_usd(self.last)
        self.assertTrue(out["frozen"])
        self.assertEqual(Path(out["usd"]).resolve(), self.version.resolve())
        self.assertEqual(out["warnings"], [])

    def test_no_freeze_keeps_last(self):
        out = freeze.freeze_usd(self.last, freeze=False)
        self.assertFalse(out["frozen"])

    def test_deep_last_and_missing_are_reported(self):
        shot = self.root / "shot_v001.usda"
        shot.write_text(_layer(["./last/asset_last.usda", "./missing.usda"]), encoding="utf-8")
        out = freeze.freeze_usd(shot)
        self.assertTrue(
            any(p.replace("\\", "/").endswith("last/asset_last.usda") for p in out["audit"]["last_pointers"])
        )
        self.assertTrue(any("missing" in p for p in out["audit"]["unresolved"]))
        self.assertEqual(len(out["warnings"]), 2)

    def test_freeze_shot_uses_frozen_stage(self):
        entry = self.root / "v002" / "proj_010_0010_v002.usda"
        entry.parent.mkdir()
        entry.write_text(_layer(["../v001/asset_v001.usda"]), encoding="utf-8")
        with mock.patch(
            "features.usd_assembler.shot_stage.write_stage",
            return_value={"entry": entry, "version": "v002", "warnings": []},
        ) as ws:
            out = freeze.freeze_shot(self.root, "010", "0010", user="t")
        self.assertTrue(ws.call_args.kwargs["frozen"])
        self.assertEqual(out["version"], "v002")
        self.assertEqual(out["warnings"], [])

    def test_next_render_dir(self):
        folder = self.root / "render"
        self.assertEqual(freeze.next_render_dir(folder), folder / "v001")
        (folder / "v001").mkdir(parents=True)
        (folder / "v004").mkdir()
        self.assertEqual(freeze.next_render_dir(folder), folder / "v005")

    def test_shot_render_folder_is_the_render_step_layout(self):
        # shots/[ep/]seq/shot/render/{default render task}/main: a task scan never sees vNNN as a task.
        with mock.patch("core.tokens_store.load_tokens", return_value={"seq": {"010": "01"}}):
            folder = freeze.shot_render_folder(self.root, "010", "0010")
        self.assertEqual(folder, self.root / "shots" / "01" / "010" / "0010" / "render" / "render" / "main")

    def test_usd_render_folder_is_beside_last_and_versions(self):
        usd = self.root / "usd" / "stage" / "last" / "p_sq010_sh0010_stage_last.usda"
        self.assertEqual(freeze.usd_render_folder(usd), self.root / "usd" / "stage" / "render")


if __name__ == "__main__":
    unittest.main()
