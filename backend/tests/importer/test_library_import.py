# test_library_import.py — USD library + free path sources of the Houdini importer HDA (ADR 0097).

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from pxr import Usd, UsdSkel
except ImportError:  # pragma: no cover
    Usd = None

from core import tokens_store as tok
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

    def test_items_are_what_is_assembled_and_follow_live(self):
        items = library_import.library_items(self.tmp)
        self.assertEqual([i["key"] for i in items], ["component:hero", "assembly:park", "shot:010/0020"])
        self.assertEqual([i["versions"] for i in items], [["live"]] * 3)
        # Type / Classe / Sequence menus of the importer (2026-09-19).
        self.assertEqual([(i["kind"], i["name"], i["type"]) for i in items],
                         [("asset", "hero", "char"), ("decor", "park", "set"), ("shot", "0020", "")])

    def test_an_item_and_its_file_name_each_other(self):
        for key, file in {
            "component:hero": "assets/char/hero/usd/asset_hero.usda",
            "assembly:park": "assets/set/park/usd/set_park.usda",
            "shot:010/0020": "shots/010/0020/usd/shot_010_0020.usda",
        }.items():
            resolved = library_import.resolve_library_item(self.tmp, key)
            self.assertTrue(resolved["ok"], resolved)
            self.assertEqual(Path(resolved["path"]).relative_to(self.tmp).as_posix(), file)
            self.assertEqual(library_import.importer_source_for_file(self.tmp, self.tmp / file),
                             {"source_mode": "library", "lib_item": key, "lib_version": "live"})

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

    def test_resolve_errors(self):
        r = library_import.resolve_library_item
        self.assertFalse(r(self.tmp, "component:hero", "v009")["ok"])
        self.assertFalse(r(self.tmp, "component:nope")["ok"])
        self.assertFalse(r(self.tmp, "shot:010/0030")["ok"])        # not assembled yet
        self.assertFalse(r(self.tmp, "shot:010/0099")["ok"])
        self.assertFalse(r(self.tmp, "assembly:hero")["ok"])        # hero is no decor
        self.assertFalse(r(self.tmp, "component:park")["ok"])       # park is a decor
        self.assertFalse(r(self.tmp, "bad")["ok"])
        self.assertFalse(r(self.tmp, "component:hero", "../x")["ok"])
        self.assertFalse(r(self.tmp, "component:hero", "LIVE")["ok"])


@unittest.skipIf(Usd is None, "pxr not available")
class ProbeFile(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="flux_probefile_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_flux_token_is_expanded_and_skeleton_reported(self):
        f = self.tmp / "DOSSIER_PROJETS" / "anim.usda"
        f.parent.mkdir(parents=True)
        st = Usd.Stage.CreateNew(str(f))
        UsdSkel.Root.Define(st, "/A")
        UsdSkel.Skeleton.Define(st, "/A/Skeleton")
        st.GetRootLayer().Save()
        with mock.patch("core.paths.get_flux_root", return_value=self.tmp):
            r = library_import.probe_file("$FLUX/DOSSIER_PROJETS/anim.usda")
        self.assertTrue(r["ok"] and r["has_skel"])
        self.assertEqual(r["path"], "$FLUX/DOSSIER_PROJETS/anim.usda")

    def test_missing_or_empty(self):
        self.assertFalse(library_import.probe_file("")["ok"])
        self.assertFalse(library_import.probe_file(str(self.tmp / "nope.usd"))["ok"])


if __name__ == "__main__":
    unittest.main()
