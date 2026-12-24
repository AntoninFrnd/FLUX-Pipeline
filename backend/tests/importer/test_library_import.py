# test_library_import.py — USD library + free path sources of the Houdini importer HDA (ADR 0097).

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import tokens_store as tok
from dcc.houdini.hda import project_reader
from features.importer import library_import
from flux_naming import layout
from flux_naming import tokens as naming_tokens

_HERO = {"project": "proj", "type": "char", "name": "hero"}
_PARK = {"project": "proj", "type": "set", "name": "park"}


_SHOT = {"project": "proj", "seq": "010", "shot": "0020"}


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#usda 1.0\n", encoding="utf-8")
    return path


class LibraryImport(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="flux_libimp_")) / "proj"
        self.tmp.mkdir()
        self.addCleanup(shutil.rmtree, self.tmp.parent, True)
        tokens = naming_tokens.build_default_tokens()
        tokens["type"].append("set")
        tokens["name"].update({"hero": "char", "park": "set"})
        tokens["name"]["later"] = "char"
        tokens["seq"]["010"] = None
        tokens["shot"].update({"010/0020": {}, "010/0030": {}})
        tok.save_tokens(self.tmp, tokens)
        for entity in (_HERO, _PARK, _SHOT):
            _touch(layout.usd_entry_file(self.tmp, entity))

    def test_the_reader_of_houdini_lists_what_is_assembled(self):
        items = project_reader.assembled_files(self.tmp)
        self.assertEqual([(i["key"], i["kind"], i["name"], i["type"], i["seq"]) for i in items],
                         [("component:hero", "asset", "hero", "char", ""),
                          ("assembly:park", "decor", "park", "set", ""),
                          ("shot:010/0020", "shot", "0020", "", "010")])
        for item in items:
            self.assertEqual(library_import.importer_source_for_file(self.tmp, item["path"]),
                             {"source_mode": "library", "lib_item": item["key"]})

    def test_a_file_outside_its_folder_is_a_free_file(self):
        stray = _touch(self.tmp / "tmp" / "asset_hero.usda")
        self.assertEqual(library_import.importer_source_for_file(self.tmp, stray)["source_mode"], "file")

    def test_component_folder_is_not_a_step(self):
        # assets/{type}/{name}/usd holds the generated asset (ADR 0018/0097): never a step.
        from features.importer.api import path_to_tokens

        rel = ["assets", "char", "hero", "usd", "asset_hero.usda"]
        tok = path_to_tokens(self.tmp, rel)
        self.assertEqual((tok["type"], tok["name"], tok["step"]), ("char", "hero", ""))
        tok = path_to_tokens(self.tmp, ["assets", "char", "hero", "rig", "rig", "main", "v004", "x.usd"])
        self.assertEqual((tok["step"], tok["task"], tok["variant"], tok["version"]),
                         ("rig", "rig", "main", "v004"))

    def test_importer_source_tokens_only_when_they_resolve_to_the_file(self):
        base = "proj_char_hero_rig_rig_main"
        root = self.tmp / "assets" / "char" / "hero" / "rig" / "rig" / "main" / "v004" / f"{base}_v004.usd"
        skel = root.with_name(f"{base}_v004_skel.usd")
        with mock.patch("features.importer.api.resolve_import_path",
                        return_value={"ok": True, "path": str(root)}) as res:
            self.assertEqual(library_import.importer_source_for_file(self.tmp, root), {
                "source_mode": "tokens", "flux_type": "char", "flux_name": "hero", "flux_ep": "",
                "flux_seq": "", "flux_shot": "", "flux_step": "rig", "flux_task": "rig",
                "flux_variant": "main", "flux_version": "v004"})
            self.assertEqual(res.call_args.args[-1], "v004")
            self.assertEqual(library_import.importer_source_for_file(self.tmp, skel),
                             {"source_mode": "file", "free_path": str(skel)})


if __name__ == "__main__":
    unittest.main()
