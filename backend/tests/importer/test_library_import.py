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


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#usda 1.0\n", encoding="utf-8")
    return path


def _lib(project: Path) -> dict:
    """Product files on disk (ADR 0097) + what build_library reports for them."""
    for ver in ("v002", "live"):
        _touch(layout.product_file(project, _HERO, "component", ver))
    for ver in ("v003", "live"):
        _touch(layout.product_file(project, _PARK, "assembly", ver))
    return {
        "components": [{"name": "hero", "type": "char", "versions": ["v001", "v002"],
                        "live": str(layout.product_file(project, _HERO, "component"))}],
        "assemblies": [{"name": "park", "type": "set", "instances": [], "versions": ["v001", "v003"]}],
    }


class LibraryImport(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="flux_libimp_")) / "proj"
        self.tmp.mkdir()
        self.addCleanup(shutil.rmtree, self.tmp.parent, True)
        tokens = naming_tokens.build_default_tokens()
        tokens["type"].append("set")
        tokens["name"].update({"hero": "char", "park": "set"})
        tok.save_tokens(self.tmp, tokens)
        self.lib = _lib(self.tmp)
        patcher = mock.patch("features.usd_assembler.library.build_library", return_value=self.lib)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_items_list_components_then_assemblies_with_versions(self):
        items = library_import.library_items(self.tmp)
        self.assertEqual([i["key"] for i in items], ["component:hero", "assembly:park"])
        self.assertEqual(items[0]["versions"], ["live", "v002", "v001"])
        self.assertEqual(items[1]["versions"], ["live", "v003", "v001"])
        # Type / Classe / Sequence menus of the importer (2026-09-19).
        self.assertEqual([(i["kind"], i["name"], i["type"]) for i in items],
                         [("asset", "hero", "char"), ("decor", "park", "set")])

    def test_resolve_live_and_frozen_versions(self):
        live = library_import.resolve_library_item(self.tmp, "component:hero")
        self.assertTrue(live["ok"], live)
        self.assertEqual(Path(live["path"]), layout.product_file(self.tmp, _HERO, "component", "live"))
        v2 = library_import.resolve_library_item(self.tmp, "component:hero", "v002")
        self.assertEqual(Path(v2["path"]).relative_to(self.tmp).as_posix(),
                         "assets/char/hero/usd/component/v002/proj_char_hero_component_v002.usda")
        park = library_import.resolve_library_item(self.tmp, "assembly:park", "v003")
        self.assertEqual((park["ok"], park["kind"]), (True, "assembly"))
        self.assertEqual(Path(park["path"]), layout.product_file(self.tmp, _PARK, "assembly", "v003"))

    def test_importer_source_library_entries(self):
        src = library_import.importer_source_for_file
        self.assertEqual(src(self.tmp, layout.product_file(self.tmp, _HERO, "component")),
                         {"source_mode": "library", "lib_item": "component:hero", "lib_version": "live"})
        self.assertEqual(src(self.tmp, layout.product_file(self.tmp, _HERO, "component", "v002"))["lib_version"],
                         "v002")
        self.assertEqual(src(self.tmp, layout.product_file(self.tmp, _PARK, "assembly", "v003")),
                         {"source_mode": "library", "lib_item": "assembly:park", "lib_version": "v003"})
        # A product name outside its product folder is a free file.
        stray = _touch(self.tmp / "tmp" / "proj_char_hero_component_v002.usda")
        self.assertEqual(src(self.tmp, stray)["source_mode"], "file")

    def test_component_folder_is_not_a_step(self):
        # assets/{type}/{name}/usd holds the generated asset (ADR 0018/0097): never a step.
        from features.importer.api import path_to_tokens

        rel = ["assets", "char", "hero", "usd", "component", "v002", "proj_char_hero_component_v002.usda"]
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
