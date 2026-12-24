# test_live_pointer.py - ADR 0017 on the ADR 0097 folders: immutable vNNN/, LIVE in live/ as
# USD layer / copy / .link, .bgeo.sc, project storage settings, locked LIVE.

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from flux_naming.naming import get_base_name, parse_filename, strip_version
from core.publish_store import live_pointer as lp
from core.publish_store import usd_pointer
from core.publish_store.publish_layout import (
    find_live_file, highest_flat_version, live_version_label,
    next_publish_version, publish_into_layout,
)
from core.publish_store.version_resolver import get_live_file

_BASE = "proj_char_hero_geo_modeling_main"

_USDA = """#usda 1.0
(
    defaultPrim = "hero"
    metersPerUnit = 0.01
    upAxis = "Z"
    startTimeCode = 1001
    endTimeCode = 1100
)

def Xform "hero"
{
}
"""


def _src(dir_: Path, name: str, text: str = "x") -> Path:
    p = dir_ / name
    p.write_text(text)
    return p


def _v(dest: Path, n: int, ext: str) -> Path:
    return dest / f"v{n:03d}" / f"{_BASE}_v{n:03d}{ext}"


def _live(dest: Path, ext: str, suffix: str = "") -> Path:
    return dest / "live" / f"{_BASE}_live{ext}{suffix}"


def _leftovers(dest: Path) -> list[Path]:
    """Temp files or lock a write forgot."""
    return list(dest.rglob(f"{lp.TMP_PREFIX}*"))


def _header(*lines: str) -> str:
    return "\n".join(["#usda 1.0", "(", *lines, ")", "", 'def Xform "hero"', "{", "}", ""])


class Classification(unittest.TestCase):
    def test_default_rules(self):
        self.assertEqual(lp.classify(".usd", 10), lp.MODE_LAYER)
        self.assertEqual(lp.classify(".usdc", 10), lp.MODE_LAYER)
        self.assertEqual(lp.classify(".usdz", 10), lp.MODE_COPY)
        self.assertEqual(lp.classify(".abc", 10), lp.MODE_COPY)
        self.assertEqual(lp.classify(".bgeo.sc", 10), lp.MODE_COPY)
        self.assertEqual(lp.classify(".vdb", 10), lp.MODE_LINK)
        self.assertEqual(lp.classify(".exr", 10, is_sequence=True), lp.MODE_LINK)

    def test_size_rule_wins_over_type_except_usd(self):
        big = 3 * 1024 ** 3
        self.assertEqual(lp.classify(".abc", big), lp.MODE_LINK)
        self.assertEqual(lp.classify(".usd", big), lp.MODE_LAYER)
        settings = {"live_mode": {".abc": "copy"}, "live_link_threshold_gb": 5}
        self.assertEqual(lp.classify(".abc", big, settings=settings), lp.MODE_COPY)

    def test_project_override(self):
        settings = {"live_mode": {".abc": "link", ".fbx": "layer"}, "live_link_threshold_gb": 2}
        self.assertEqual(lp.classify(".abc", 10, settings=settings), lp.MODE_LINK)
        # layer is meaningless outside USD: ignored
        self.assertEqual(lp.classify(".fbx", 10, settings=settings), lp.MODE_COPY)

    def test_storage_settings_from_project_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "project.json").write_text(json.dumps({"storage": {
                "live_mode": {"abc": "link", ".obj": "bogus"},
                "live_link_threshold_gb": 0.5,
            }}))
            dest = proj / "assets" / "char" / "hero" / "geo" / "modeling" / "main"
            dest.mkdir(parents=True)
            s = lp.load_storage_settings(dest)
            self.assertEqual(s["live_mode"], {".abc": "link"})
            self.assertEqual(s["live_link_threshold_gb"], 0.5)
            _, ver = publish_into_layout(_src(proj, "a.abc"), dest, _BASE)
            self.assertTrue(_live(dest, ".abc", ".link").is_file())
            self.assertFalse(_live(dest, ".abc").exists())
            self.assertEqual(ver, 1)

    def test_storage_settings_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = lp.load_storage_settings(Path(tmp))
            self.assertEqual(s, {"live_mode": {}, "live_link_threshold_gb": 2.0})


class Names(unittest.TestCase):
    def test_parse_published_name(self):
        self.assertEqual(lp.parse_published_name("a_live.bgeo.sc"), ("a_live", ".bgeo.sc", "data"))
        self.assertEqual(lp.parse_published_name("a_live.abc.flux.json"), ("a_live", ".abc", "meta"))
        self.assertEqual(lp.parse_published_name("a_live.abc.link"), ("a_live", ".abc", "link"))
        self.assertEqual(lp.parse_published_name("a_v002.usd"), ("a_v002", ".usd", "data"))

    def test_bgeo_sc_naming(self):
        self.assertEqual(get_base_name(f"{_BASE}_live.bgeo.sc"), _BASE)
        self.assertEqual(get_base_name(f"{_BASE}_v003.bgeo.sc"), _BASE)
        self.assertEqual(strip_version(f"{_BASE}_v003.bgeo.sc"), f"{_BASE}.bgeo.sc")
        parsed = parse_filename(f"{_BASE}_live.bgeo.sc")
        self.assertEqual((parsed["variant"], parsed["version"], parsed["extension"]),
                         ("main", "live", "bgeo.sc"))


class LayerLive(unittest.TestCase):
    def test_usda_pointer_repeats_root_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            path, ver = publish_into_layout(_src(tmp, "a.usda", _USDA), dest, _BASE, user="adam")
            self.assertEqual((path, ver), (_live(dest, ".usda"), 1))
            text = path.read_text()
            self.assertIn(f"@../v001/{_BASE}_v001.usda@", text)
            self.assertIn('defaultPrim = "hero"', text)
            self.assertIn("metersPerUnit = 0.01", text)
            self.assertIn('upAxis = "Z"', text)
            self.assertIn("startTimeCode = 1001.0", text)
            flux = usd_pointer.read_layer_flux(path)
            self.assertEqual(flux["version"], "v001")
            self.assertEqual(flux["target"], f"../v001/{_BASE}_v001.usda")
            self.assertEqual(flux["user"], "adam")
            self.assertEqual(_v(dest, 1, ".usda").read_text(), _USDA)
            self.assertFalse(_live(dest, ".usda", ".flux.json").exists())

            publish_into_layout(_src(tmp, "b.usda", _USDA), dest, _BASE)
            self.assertEqual(live_version_label(dest, _BASE, ".usda"), "v002")
            self.assertEqual(highest_flat_version(dest, _BASE, ".usda"), 2)

    def test_pointer_layer_opens_in_usd(self):
        try:
            from pxr import Sdf, Usd
        except ImportError:
            self.skipTest("pxr not available")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            path, _ = publish_into_layout(_src(tmp, "a.usda", _USDA), dest, _BASE)
            stage = Usd.Stage.Open(str(path))
            self.assertTrue(stage.GetPrimAtPath("/hero").IsValid())
            self.assertEqual(stage.GetDefaultPrim().GetName(), "hero")
            del stage
            # crate pointer for .usdc
            crate_src = tmp / "c.usdc"
            Sdf.Layer.OpenAsAnonymous(str(_src(tmp, "c.usda", _USDA))).Export(str(crate_src))
            cpath, _ = publish_into_layout(crate_src, dest, _BASE)
            self.assertEqual(cpath, _live(dest, ".usdc"))
            self.assertFalse(cpath.read_bytes().startswith(b"#usda"))
            self.assertEqual(usd_pointer.read_layer_flux(cpath)["version"], "v001")
            stage = Usd.Stage.Open(str(cpath))
            self.assertTrue(stage.GetPrimAtPath("/hero").IsValid())
            del stage

    def test_one_live_per_usd_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            publish_into_layout(_src(tmp, "a.usda", _USDA), dest, _BASE)
            publish_into_layout(_src(tmp, "b.usda", _USDA), dest, _BASE)
            _, ver = publish_into_layout(_src(tmp, "c.usd", _USDA), dest, _BASE)
            self.assertEqual(ver, 1)
            self.assertEqual(live_version_label(dest, _BASE, ".usda"), "v002")
            self.assertEqual(live_version_label(dest, _BASE, ".usd"), "v001")


class LinkLive(unittest.TestCase):
    def test_heavy_file_gets_a_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            settings = {"live_mode": {}, "live_link_threshold_gb": 1e-9}
            publish_into_layout(_src(tmp, "a.abc", "small-copy"), dest, _BASE,
                                settings={"live_mode": {}, "live_link_threshold_gb": 2})
            self.assertTrue(_live(dest, ".abc").is_file())
            path, ver = publish_into_layout(_src(tmp, "b.abc", "heavy"), dest, _BASE,
                                            settings=settings)
            self.assertEqual((path, ver), (_v(dest, 2, ".abc"), 2))
            data = json.loads(_live(dest, ".abc", ".link").read_text())
            self.assertEqual(data["target"], f"../v002/{_BASE}_v002.abc")
            self.assertEqual(data["version"], "v002")
            # stale copy + sidecar removed, both versions kept
            self.assertFalse(_live(dest, ".abc").exists())
            self.assertFalse(_live(dest, ".abc", ".flux.json").exists())
            self.assertEqual(_v(dest, 1, ".abc").read_text(), "small-copy")
            # readers follow the link
            self.assertEqual(find_live_file(dest, _BASE, "abc").resolve(),
                             _v(dest, 2, ".abc").resolve())
            self.assertEqual(get_live_file(dest, _BASE).read_text(), "heavy")
            self.assertEqual(next_publish_version(dest, _BASE, ".abc"), 3)


class NeverBackwards(unittest.TestCase):
    """Two people publish at once: whoever finishes live, LIVE is the newest version."""

    def _two_versions(self, tmp: Path, ext: str, text: str) -> tuple[Path, list[tuple[Path, int]]]:
        dest = tmp / "main"
        return dest, [lp.write_version(_src(tmp, f"{n}{ext}", text), dest, _BASE, ext, 1) for n in "ab"]

    def test_slow_old_publish_keeps_the_newer_live(self):
        for ext, mode in ((".usda", lp.MODE_LAYER), (".abc", lp.MODE_COPY), (".vdb", lp.MODE_LINK)):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                dest, (old, new) = self._two_versions(Path(tmp), ext, _USDA)
                newest = lp.write_live(dest, _BASE, ext, *new, mode)
                self.assertEqual(lp.write_live(dest, _BASE, ext, *old, mode), newest)
                self.assertEqual(lp.read_live(dest, _BASE, ext)["version"], "v002")
                self.assertEqual(_leftovers(dest), [])

    def test_deleted_newer_version_gives_its_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest, (old, new) = self._two_versions(Path(tmp), ".usda", _USDA)
            lp.write_live(dest, _BASE, ".usda", *new, lp.MODE_LAYER)
            shutil.rmtree(new[0].parent)
            lp.write_live(dest, _BASE, ".usda", *old, lp.MODE_LAYER)
            self.assertEqual(lp.read_live(dest, _BASE, ".usda")["version"], "v001")

    def test_many_publishes_at_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            sources = [_src(tmp, f"{n}.abc", f"content {n}") for n in range(12)]
            with ThreadPoolExecutor(12) as pool:
                results = list(pool.map(lambda source: publish_into_layout(source, dest, _BASE), sources))
            self.assertEqual(sorted(ver for _path, ver in results), list(range(1, 13)))
            self.assertEqual(live_version_label(dest, _BASE, ".abc"), "v012")
            self.assertEqual(_live(dest, ".abc").read_text(), _v(dest, 12, ".abc").read_text())
            self.assertEqual(_leftovers(dest), [])


class HonestLive(unittest.TestCase):
    """LIVE never names another version than its data, and never hides a broken write."""

    def test_crash_before_the_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            publish_into_layout(_src(tmp, "a.abc", "v1"), dest, _BASE)
            with mock.patch.object(lp, "write_json", side_effect=KeyboardInterrupt), \
                    self.assertRaises(KeyboardInterrupt):
                publish_into_layout(_src(tmp, "b.abc", "v2"), dest, _BASE)
            self.assertEqual(_live(dest, ".abc").read_text(), "v2")
            self.assertEqual(lp.read_live(dest, _BASE, ".abc")["version"], "v002")
            late = _v(dest, 1, ".abc")
            lp.write_live(dest, _BASE, ".abc", late, 1, lp.MODE_COPY)
            self.assertEqual(_live(dest, ".abc").read_text(), "v2")

            publish_into_layout(_src(tmp, "c.abc", "v3"), dest, _BASE)
            self.assertEqual(lp.read_live(dest, _BASE, ".abc")["version"], "v003")

    def test_cut_copy_is_refused(self):
        def cut(source, target):
            Path(target).write_bytes(Path(source).read_bytes()[:2])

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            with mock.patch.object(lp.copy_limits, "copy_file", side_effect=cut), self.assertRaises(OSError):
                publish_into_layout(_src(tmp, "a.abc", "12345678"), dest, _BASE)
            self.assertEqual(list(dest.rglob("*.abc")), [])

    def test_missing_version_never_becomes_live(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "main"
            self.assertIsNone(lp.write_live(dest, _BASE, ".usda", _v(dest, 1, ".usda"), 1, lp.MODE_LAYER))
            self.assertFalse(dest.exists())

    def test_deleted_file_gives_its_place_though_its_folder_stays(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            for ext in (".usda", ".abc"):
                publish_into_layout(_src(tmp, f"a{ext}", _USDA), dest, _BASE)
                publish_into_layout(_src(tmp, f"b{ext}", _USDA), dest, _BASE)
            _v(dest, 2, ".usda").unlink()
            _v(dest, 1, ".usda").unlink()
            publish_into_layout(_src(tmp, "c.usda", _USDA), dest, _BASE)
            self.assertEqual(lp.read_live(dest, _BASE, ".usda")["version"], "v001")

    def test_damaged_pointer_is_replaced_by_the_next_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            path, _ver = publish_into_layout(_src(tmp, "a.usda", _USDA), dest, _BASE)
            path.write_text(path.read_text()[:60])
            self.assertIsNone(lp.read_live(dest, _BASE, ".usda")["version"])
            publish_into_layout(_src(tmp, "b.usda", _USDA), dest, _BASE)
            self.assertEqual(lp.read_live(dest, _BASE, ".usda")["version"], "v002")

    def test_held_file_keeps_the_whole_previous_live(self):
        """From link to copy and back, with the old file open: every way to read LIVE still agrees."""
        link_all, copy_all = {"live_link_threshold_gb": 1e-12}, {"live_link_threshold_gb": 2}
        for before, after, held_suffix in ((link_all, copy_all, ".link"), (copy_all, link_all, "")):
            with self.subTest(held=held_suffix), tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                dest = tmp / "main"
                publish_into_layout(_src(tmp, "a.abc", "v1"), dest, _BASE, settings=before)
                files = {p.name: p.read_bytes() for p in lp.live_dir(dest).iterdir()}
                with open(_live(dest, ".abc", held_suffix), "rb"), mock.patch.object(lp, "REPLACE_DELAY_S", 0):
                    path, _ver = publish_into_layout(_src(tmp, "b.abc", "v2"), dest, _BASE, settings=after)
                self.assertEqual(path, _v(dest, 2, ".abc"))
                self.assertEqual({p.name: p.read_bytes() for p in lp.live_dir(dest).iterdir()}, files)

    def test_light_version_late_behind_a_heavy_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            newer = lp.version_file(dest, _BASE, 5, ".abc")
            newer.parent.mkdir(parents=True)
            newer.write_text("heavy")
            real_write = lp.write_version

            def slow_write(*args):
                written = real_write(*args[:4], 1)
                lp.write_live(dest, _BASE, ".abc", newer, 5, lp.MODE_LINK)
                return written

            with mock.patch.object(lp, "write_version", side_effect=slow_write):
                path, ver = publish_into_layout(_src(tmp, "a.abc", "light"), dest, _BASE)
            self.assertEqual((path, ver), (_v(dest, 1, ".abc"), 1))
            self.assertEqual(lp.read_live(dest, _BASE, ".abc")["version"], "v005")

    def test_newest_of_link_and_copy_wins_whatever_the_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            link_all = {"live_link_threshold_gb": 1e-12}
            publish_into_layout(_src(tmp, "a.abc", "heavy"), dest, _BASE, settings=link_all)
            link = _live(dest, ".abc", ".link").read_bytes()
            publish_into_layout(_src(tmp, "b.abc", "light"), dest, _BASE)
            _live(dest, ".abc", ".link").write_bytes(link)  # left by a crash, and now the most recent file
            self.assertEqual(lp.read_live(dest, _BASE, ".abc")["version"], "v002")

            _live(dest, ".abc", ".flux.json").unlink()
            _live(dest, ".abc").unlink()
            _v(dest, 1, ".abc").unlink()
            self.assertIsNone(lp.read_live(dest, _BASE, ".abc"))


class PointerMetadata(unittest.TestCase):
    """Whoever opens live/ gets the scene of the version: USD reads these fields on the opened layer only."""

    def _pointer_info(self, text: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            path, _ver = publish_into_layout(_src(tmp, "a.usda", text), tmp / "main", _BASE)
            self.assertEqual(path.parent.name, "live")
            return usd_pointer.read_usd_root_info(path)

    def test_render_settings_and_units(self):
        info = self._pointer_info(_header('renderSettingsPrimPath = "/Render/karma"', "kilogramsPerUnit = 1.5",
                                          "timeCodesPerSecond = 25"))
        self.assertEqual(info, {"renderSettingsPrimPath": "/Render/karma", "kilogramsPerUnit": 1.5,
                                "timeCodesPerSecond": 25.0})

    def test_header_longer_than_one_read(self):
        note = "x" * 200000
        info = self._pointer_info(_header(f'doc = """{note} (") """', 'defaultPrim = "hero"'))
        self.assertEqual(info, {"defaultPrim": "hero"})

    def test_lookalikes_are_not_metadata(self):
        info = self._pointer_info(_header(
            '"""upAxis = "X" ) """', "# metersPerUnit = 5", "customLayerData = {", '    string defaultPrim = "wrong"',
            '    string note = "upAxis = \\"Y\\""', "}", "subLayers = [", "    @./a (1).usd@ (offset = 10)", "]",
            'defaultPrim = "hero"'))
        self.assertEqual(info, {"defaultPrim": "hero"})

    def test_empty_layer(self):
        self.assertEqual(self._pointer_info("#usda 1.0\n"), {})

    def test_file_without_header(self):
        self.assertEqual(self._pointer_info('#usda 1.0\n\ndef Xform "hero" (\n    kind = "component"\n)\n{\n}\n'), {})

    def test_binary_version_without_usd_library_leaves_live_behind(self):
        try:
            from pxr import Sdf
        except ImportError:
            self.skipTest("pxr not available")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            for ext in (".usd", ".usdc"):
                binary = tmp / f"binary{ext}"
                Sdf.Layer.OpenAsAnonymous(str(_src(tmp, "a.usda", _USDA))).Export(str(binary), args={"format": "usdc"}
                                                                                  if ext == ".usd" else {})
                with self.subTest(ext=ext):
                    with mock.patch.dict(sys.modules, {"pxr": None}):
                        path, _ver = publish_into_layout(binary, dest, _BASE)
                    self.assertEqual(path, _v(dest, 1, ext))
                    self.assertIsNone(lp.read_live(dest, _BASE, ext))

                    path, _ver = publish_into_layout(binary, dest, _BASE)
                    self.assertEqual(usd_pointer.read_usd_root_info(path)["defaultPrim"], "hero")


class Concurrency(unittest.TestCase):
    def test_existing_target_bumps_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            _v(dest, 1, ".abc").parent.mkdir(parents=True)
            _v(dest, 1, ".abc").write_text("other publisher")
            path, ver = lp.write_version(_src(tmp, "a.abc", "mine"), dest, _BASE, ".abc", 1)
            self.assertEqual((path, ver), (_v(dest, 2, ".abc"), 2))
            self.assertEqual(_v(dest, 1, ".abc").read_text(), "other publisher")
            self.assertEqual(_leftovers(dest), [])

    def test_locked_live_keeps_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            publish_into_layout(_src(tmp, "a.abc", "v1"), dest, _BASE)
            real_replace = os.replace

            def locked(src, dst):
                if Path(dst).name == f"{_BASE}_live.abc":
                    raise PermissionError("locked by a DCC")
                return real_replace(src, dst)

            with mock.patch.object(lp.os, "replace", side_effect=locked), \
                    mock.patch.object(lp, "REPLACE_DELAY_S", 0):
                path, ver = publish_into_layout(_src(tmp, "b.abc", "v2"), dest, _BASE)
            self.assertEqual((path, ver), (_v(dest, 2, ".abc"), 2))
            self.assertEqual(_live(dest, ".abc").read_text(), "v1")
            self.assertEqual(live_version_label(dest, _BASE, ".abc"), "v001")
            self.assertEqual(_leftovers(dest), [])

    def test_bgeo_sc_single_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "main"
            publish_into_layout(_src(tmp, "a.bgeo.sc", "1"), dest, _BASE)
            path, ver = publish_into_layout(_src(tmp, "b.bgeo.sc", "2"), dest, _BASE)
            self.assertEqual((path.name, ver), (f"{_BASE}_live.bgeo.sc", 2))
            self.assertTrue(_v(dest, 2, ".bgeo.sc").is_file())
            self.assertTrue(_live(dest, ".bgeo.sc", ".flux.json").is_file())
            self.assertEqual(highest_flat_version(dest, _BASE, ".bgeo.sc"), 2)
            self.assertEqual(highest_flat_version(dest, _BASE, ".sc"), 0)


if __name__ == "__main__":
    unittest.main()
