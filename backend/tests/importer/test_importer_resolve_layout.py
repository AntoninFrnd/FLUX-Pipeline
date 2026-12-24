# test_importer_resolve_layout.py — end-to-end entity -> {variant} folder -> import over the
# ADR 0097 publish layout (vNNN/<base>_vNNN.ext + live/<base>_live.ext[.link]), with a real
# tokens.json project.

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from dcc.houdini.hda import project_reader
from features.importer import api as ir
from core.tokens_store import save_tokens
from flux_naming.tokens import build_default_tokens
from core.publish_store.resolve import resolve_publish_path
from core.publish_store.publish_layout import finalize_rendered_version, publish_into_layout

# Default tokens only: type char, step rig (task rigging), variant main.
_ENTITY = {"type": "char", "name": "cecile", "step": "rig", "task": "rigging"}
_BASE = "proj_char_cecile_rig_rigging_main"
_EXPECT_REL = ("assets", "char", "cecile", "rig", "rigging", "main")
_SHOT = {"seq": "010", "shot": "0020", "step": "light", "task": "lighting"}
_SHOT_BASE = "proj_sq010_sh0020_light_lighting_main"


class _ProjectCase(unittest.TestCase):
    def setUp(self):
        ir._CACHE.clear()  # backend TTL cache would otherwise hide fresh disk state
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.proj = self.tmp / "proj"   # folder name = project token
        self.proj.mkdir()
        save_tokens(self.proj, build_default_tokens())

    def _src(self, name: str, text: str) -> Path:
        src_dir = self.tmp / "src"
        src_dir.mkdir(exist_ok=True)
        src = src_dir / name
        src.write_text(f"#usda 1.0\n# {text}\n" if name.endswith(".usd") else text)
        return src

    def _publish(self, n: int, ext: str = ".usd", base: str = _BASE, settings: dict | None = None) -> Path:
        """Publish *n* successive versions; return the resolved {variant} folder."""
        dest = resolve_publish_path(self.proj, f"{base}_live{ext}")
        for i in range(1, n + 1):
            publish_into_layout(self._src(f"v{i}{ext}", f"v{i}"), dest, base, settings=settings)
        ir._CACHE.clear()
        return dest

    def _versions(self) -> list[str]:
        return project_reader.versions(self.proj, {"variant": "main", **_ENTITY})

    def _resolve(self, entity: dict, version: str = "live") -> dict:
        """The answer of FLUX, once checked that the nodes of Houdini, that read the folders alone, find the same."""
        found = ir.resolve_import_path(self.proj, entity, version)
        kind = "shot" if "shot" in entity else "asset"
        file = project_reader.published_file(self.proj, {"kind": kind, "variant": "main", **entity}, version.lower())
        self.assertEqual(file, Path(found["path"]) if found["ok"] else None)
        return found


class ImporterResolveLayout(_ProjectCase):
    def test_entity_resolves_to_variant_folder(self):
        dest = resolve_publish_path(self.proj, f"{_BASE}_live.usd")
        self.assertEqual(dest, self.proj.joinpath(*_EXPECT_REL))
        self.assertEqual(ir._resolver().publish_folder(self.proj, _ENTITY), dest)
        # Uppercase input and an explicit default variant give the same folder.
        self.assertEqual(ir._resolver().publish_folder(self.proj, {**{k: v.upper() for k, v in _ENTITY.items()},
                                                        "variant": "main"}), dest)

    def test_unknown_step_is_refused(self):
        self.assertIsNone(ir._resolver().publish_folder(self.proj, {**_ENTITY, "step": "nope"}))
        res = self._resolve({**_ENTITY, "step": "nope"})
        self.assertFalse(res["ok"])

    def test_first_publish_live_is_a_pointer_layer(self):
        dest = self._publish(1)
        self.assertEqual(self._versions(), ["live", "v001"])
        res = self._resolve(_ENTITY, "live")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["ext"], ".usd")
        self.assertEqual(Path(res["path"]), dest / "live" / f"{_BASE}_live.usd")
        # ADR 0017: a USD live is a pointer layer on the version
        self.assertIn(f"@../v001/{_BASE}_v001.usd@", Path(res["path"]).read_text())

    def test_second_publish_exposes_live_and_versions(self):
        dest = self._publish(2)
        self.assertEqual(self._versions(), ["live", "v002", "v001"])
        live = self._resolve(_ENTITY, "LIVE")
        self.assertIn(f"@../v002/{_BASE}_v002.usd@", Path(live["path"]).read_text())
        v1 = self._resolve(_ENTITY, "v001")
        self.assertTrue(v1["ok"], v1)
        self.assertEqual(Path(v1["path"]), dest / "v001" / f"{_BASE}_v001.usd")
        self.assertIn("# v1", Path(v1["path"]).read_text())

    def test_missing_version_reports_not_found(self):
        self._publish(1)
        self.assertFalse(self._resolve(_ENTITY, "v999")["ok"])
        self.assertFalse(self._resolve(_ENTITY, "bogus")["ok"])

    def test_nothing_published(self):
        self.assertEqual(self._versions(), [])
        self.assertFalse(self._resolve(_ENTITY)["ok"])

    def test_importer_follows_link(self):
        # Moved from tests/publisher/test_live_pointer (2b): a .link live loads its vNNN target.
        dest = self._publish(1, ".abc", settings={"live_mode": {".abc": "link"}})
        self.assertTrue((dest / "live" / f"{_BASE}_live.abc.link").is_file())
        self.assertEqual(self._versions(), ["live", "v001"])
        res = self._resolve(_ENTITY, "live")
        self.assertTrue(res["ok"], res)
        self.assertEqual(Path(res["path"]), dest / "v001" / f"{_BASE}_v001.abc")
        self.assertEqual(res["ext"], ".abc")

    def test_usd_preferred_over_dcc_scene(self):
        dest = self._publish(1, ".ma")
        publish_into_layout(self._src("v1.usd", "v1"), dest, _BASE)
        ir._CACHE.clear()
        self.assertEqual(self._resolve(_ENTITY, "v001")["ext"], ".usd")

    def test_variants_from_disk_default_first(self):
        self._publish(1)
        alt = {**_ENTITY, "variant": "damaged"}
        dest = resolve_publish_path(self.proj, "proj_char_cecile_rig_rigging_damaged_live.usd")
        publish_into_layout(self._src("d.usd", "d"), dest, "proj_char_cecile_rig_rigging_damaged")
        ir._CACHE.clear()
        self.assertEqual(ir.get_available_variants(self.proj, _ENTITY), ["main", "damaged"])
        self.assertTrue(self._resolve(alt)["ok"])

    def test_shot_entity(self):
        dest = self._publish(1, ".usd", base=_SHOT_BASE)
        self.assertEqual(dest, self.proj / "shots" / "010" / "0020" / "light" / "lighting" / "main")
        res = self._resolve(_SHOT, "v001")
        self.assertTrue(res["ok"], res)
        self.assertEqual(Path(res["path"]), dest / "v001" / f"{_SHOT_BASE}_v001.usd")


class ImporterResolveSequence(_ProjectCase):
    """Frame sequences: vNNN/<base>_vNNN.<frame>.<ext> (Nuke / Houdini)."""

    def _sequence(self, ver: int, frames: range, link: bool = True) -> Path:
        dest = resolve_publish_path(self.proj, f"{_BASE}_live.exr")
        vdir = dest / f"v{ver:03d}"
        vdir.mkdir(parents=True, exist_ok=True)
        for f in frames:
            (vdir / f"{_BASE}_v{ver:03d}.{f:04d}.exr").write_text("x")
        if link:
            finalize_rendered_version(dest, _BASE, ".exr", ver, is_sequence=True,
                                      pattern=f"{_BASE}_v{ver:03d}.$F4.exr")
        ir._CACHE.clear()
        return dest

    def test_live_follows_sequence_link(self):
        self._sequence(1, range(1001, 1004))
        self._sequence(2, range(1001, 1006))
        res = self._resolve(_ENTITY, "live")
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["is_sequence"])
        self.assertEqual((res["first"], res["last"]), (1001, 1005))
        self.assertTrue(res["frame_pattern"].endswith(f"{_BASE}_v002.%04d.exr"))
        self.assertTrue(Path(res["path"]).exists())

    def test_live_without_link_maps_to_newest_version(self):
        self._sequence(1, range(1001, 1004), link=False)
        self._sequence(2, range(1001, 1006), link=False)
        res = self._resolve(_ENTITY, "live")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["last"], 1005)

    def test_explicit_version_sequence(self):
        self._sequence(1, range(1001, 1004))
        self._sequence(2, range(1001, 1006))
        self.assertEqual(self._versions(), ["live", "v002", "v001"])
        res = self._resolve(_ENTITY, "v001")
        self.assertTrue(res["ok"], res)
        self.assertEqual((res["first"], res["last"]), (1001, 1003))
        self.assertTrue(res["frame_pattern"].endswith("_v001.%04d.exr"))


class PathToTokens(_ProjectCase):
    def test_asset_path(self):
        rel = ["assets", "char", "cecile", "rig", "rigging", "main", "live", f"{_BASE}_live.usd"]
        self.assertEqual(ir.path_to_tokens(self.proj, rel),
                         {"type": "char", "name": "cecile", "ep": "", "seq": "", "shot": "",
                          "step": "rig", "task": "rigging", "variant": "main", "version": "live"})

    def test_partial_and_reserved(self):
        tok = ir.path_to_tokens(self.proj, ["assets", "char", "cecile"])
        self.assertEqual((tok["name"], tok["step"]), ("cecile", ""))
        self.assertEqual(ir.path_to_tokens(self.proj, ["assets", "char", "cecile", "usd", "x.usda"])["step"], "")
        self.assertEqual(ir.path_to_tokens(self.proj, ["other", "char"])["type"], "")

    def test_shot_path_with_and_without_episode(self):
        tok = ir.path_to_tokens(self.proj, ["shots", "010", "0020", "light", "lighting", "main", "v003"])
        self.assertEqual((tok["ep"], tok["seq"], tok["shot"], tok["version"]), ("", "010", "0020", "v003"))
        tokens = build_default_tokens()
        tokens["ep"] = ["001"]
        save_tokens(self.proj, tokens)
        tok = ir.path_to_tokens(self.proj, ["shots", "001", "010", "0020", "light"])
        self.assertEqual((tok["ep"], tok["seq"], tok["shot"], tok["step"]), ("001", "010", "0020", "light"))
        # seq-level work folder is not a shot
        self.assertEqual(ir.path_to_tokens(self.proj, ["shots", "010", "work", "houdini"])["shot"], "")


if __name__ == "__main__":
    unittest.main()
