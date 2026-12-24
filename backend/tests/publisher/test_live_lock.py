# test_live_lock.py - LIVE locked on a version: for every format at once, against every publish, or not at all.

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from core.publish_store import live_lock, usd_pointer
from core.publish_store import live_pointer as lp
from core.publish_store.publish_layout import finalize_rendered_version, last_problem, publish_into_layout
from features.publisher.api import live_lock_of

BASE = "proj_char_hero_geo_modeling_main"
USDA = '#usda 1.0\n(\n    defaultPrim = "hero"\n)\n\ndef Xform "hero"\n{\n}\n'
LINK_ALL = {"live_link_threshold_gb": 1e-12}


class _Task(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dest = self.root / "main"

    def publish(self, ext: str, text: str = USDA, settings: dict | None = None) -> tuple[Path, int]:
        source = self.root / f"source{ext}"
        source.write_text(text, encoding="utf-8")
        return publish_into_layout(source, self.dest, BASE, user="adam", settings=settings)

    def lock(self, version: str = "v001", **options) -> None:
        live_lock.lock_live(self.dest, BASE, version, **{"by": "EVE", "reason": "v002 is broken", **options})

    def live(self, ext: str) -> str | None:
        info = lp.read_live(self.dest, BASE, ext)
        return info["version"] if info else None

    def live_files(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in lp.live_dir(self.dest).iterdir()}

    def write_version(self, name: str, text: str = USDA) -> Path:
        path = self.dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class Lock(_Task):
    def test_a_publish_does_not_move_a_locked_live(self) -> None:
        """The three forms of LIVE: USD layer, copy, link."""
        for ext, settings, form in ((".usda", None, "layer"), (".abc", None, "copy"), (".fbx", LINK_ALL, "link")):
            with self.subTest(form=form):
                self.dest = self.root / form
                self.publish(ext, settings=settings)
                self.publish(ext, settings=settings)
                with mock.patch.object(lp, "load_storage_settings", return_value=settings or {}):
                    self.lock()
                info = lp.read_live(self.dest, BASE, ext)
                self.assertEqual((info["mode"], info["version"]), (form, "v001"))

                before = self.live_files()
                path, version = self.publish(ext, settings=settings)
                self.assertEqual((path, version), (lp.version_file(self.dest, BASE, 3, ext), 3))
                self.assertEqual(self.live_files(), before)
                self.assertEqual(last_problem(self.dest, BASE, ext, 3), "")
                self.assertEqual(live_lock_of([path]), {"version": "v001", "by": "EVE", "reason": "v002 is broken"})

                live_lock.unlock_live(self.dest, BASE, by="EVE")
                self.assertEqual(self.live(ext), "v003")
                self.assertIsNone(lp.read_lock(self.dest))
                self.assertIsNone(live_lock_of([path]))
                self.assertEqual(self.publish(ext, settings=settings)[1], 4)
                self.assertEqual(self.live(ext), "v004")

    def test_who_when_and_why_are_in_each_pointer(self) -> None:
        for ext in (".usda", ".abc"):
            self.publish(ext)
        self.lock(reason='il a dit "non"\n à refaire')
        live = lp.live_dir(self.dest)
        layer = usd_pointer.read_layer_flux(live / f"{BASE}_live.usda")
        copy = json.loads((live / f"{BASE}_live.abc.flux.json").read_text(encoding="utf-8"))
        for notes in (layer, copy):
            self.assertEqual(notes["lock_by"], "EVE")
            self.assertEqual(notes["lock_reason"], 'il a dit "non" à refaire')
            self.assertEqual(notes["lock_version"], "v001")
            self.assertTrue(notes["lock_at"].endswith("+00:00"))
        self.assertEqual(usd_pointer.read_usd_root_info(live / f"{BASE}_live.usda"), {"defaultPrim": "hero"})

    def test_a_format_published_for_the_first_time_waits_too(self) -> None:
        self.publish(".usda")
        self.lock()
        path, _version = self.publish(".abc")
        self.assertIsNone(self.live(".abc"))
        self.assertEqual(last_problem(self.dest, BASE, ".abc", 1), "")
        self.assertEqual(path.parent.name, "v001")
        live_lock.unlock_live(self.dest, BASE, by="EVE")
        self.assertEqual(self.live(".abc"), "v001")

    def test_missing_formats_are_said_before(self) -> None:
        for ext in (".usda", ".usda", ".usda", ".abc"):
            self.publish(ext)
        with self.assertRaises(live_lock.MissingFormatsError) as refused:
            self.lock("v003")
        self.assertEqual(refused.exception.formats, ["abc"])
        self.assertIsNone(lp.read_lock(self.dest))

        self.lock("v003", accept_missing=True)
        self.assertEqual((self.live(".usda"), self.live(".abc")), ("v003", "v001"))

    def test_refused_without_reason_or_version(self) -> None:
        self.publish(".abc")
        for wrong in ({"reason": " \n"}, {"version": "v009"}, {"version": "live"}):
            with self.subTest(wrong), self.assertRaises(ValueError):
                self.lock(**wrong)
        self.assertIsNone(lp.read_lock(self.dest))

    def test_one_file_per_element(self) -> None:
        for name in ("v001/{b}_v001_hero01.usda", "v001/{b}_v001_car01.usda", "v002/{b}_v002_hero01.usda"):
            path = self.write_version(name.format(b=BASE))
            element = path.name.removeprefix(f"{BASE}_{path.parent.name}")
            lp.write_live(self.dest, BASE, element, path, int(path.parent.name[1:]), lp.MODE_LAYER)
        state = live_lock.read_state(self.dest, BASE)
        self.assertEqual(state.formats, ["car01.usda", "hero01.usda"])
        with self.assertRaises(live_lock.MissingFormatsError) as refused:
            self.lock("v002")
        self.assertEqual(refused.exception.formats, ["car01.usda"])

        self.lock("v001")
        self.assertEqual((self.live("_hero01.usda"), self.live("_car01.usda")), ("v001", "v001"))
        late = self.write_version(f"v003/{BASE}_v003_car01.usda")
        self.assertIsNone(lp.write_live(self.dest, BASE, "_car01.usda", late, 3, lp.MODE_LAYER))
        live_lock.unlock_live(self.dest, BASE, by="EVE")
        self.assertEqual((self.live("_hero01.usda"), self.live("_car01.usda")), ("v002", "v003"))

    def test_sequence_and_layered_usd(self) -> None:
        for number in (1, 2):
            label = f"v{number:03d}"
            for frame in (1001, 1002):
                self.write_version(f"{label}/{BASE}_{label}.{frame}.vdb", "frame")
            finalize_rendered_version(
                self.dest, BASE, ".vdb", number, is_sequence=True, pattern=f"{BASE}_{label}.####.vdb"
            )
            root = self.write_version(f"{label}/{BASE}.usda")
            self.write_version(f"{label}/look.usda")
            self.write_version(f"{label}/{BASE}.proxy.usda")
            layered = f"{label}/{root.name}"
            lp.write_live(self.dest, BASE, ".usda", root.parent, number, lp.MODE_LAYER, layer_target=layered)
        self.assertEqual(live_lock.read_state(self.dest, BASE).formats, ["usda", "vdb"])

        self.lock("v001")
        self.assertEqual(lp.read_live(self.dest, BASE, ".vdb")["target"], self.dest / "v001")
        link = lp.read_link(lp.link_path(self.dest, BASE, ".vdb"))
        self.assertEqual(link["pattern"], f"{BASE}_v001.####.vdb")
        self.assertEqual(lp.read_live(self.dest, BASE, ".usda")["origin"], self.dest / "v001" / f"{BASE}.usda")


class AllOrNothing(_Task):
    def test_a_format_that_fails_puts_the_others_back(self) -> None:
        for ext in (".abc", ".fbx", ".usda"):
            self.publish(ext)
            self.publish(ext, USDA + "# second\n")
        before = self.live_files()
        real_replace = os.replace

        for held in (".abc", ".fbx", ".usda"):

            def refuse(source, target, held=held):
                if Path(target).name == f"{BASE}_live{held}" and Path(source).name == f"live{held}":
                    raise PermissionError("held by a software")
                real_replace(source, target)

            with (
                self.subTest(held=held),
                mock.patch.object(lp.os, "replace", side_effect=refuse),
                mock.patch.object(lp, "REPLACE_DELAY_S", 0),
            ):
                with self.assertRaises(OSError):
                    self.lock()
                self.assertEqual(self.live_files(), before)

    def test_a_label_that_cannot_be_written_puts_everything_back(self) -> None:
        for ext in (".usda", ".abc", ".abc"):
            self.publish(ext)
        before = self.live_files()
        with mock.patch.object(lp, "write_json", return_value=False), self.assertRaises(OSError):
            self.lock()
        self.assertEqual(self.live_files(), before)

    def test_one_locked_pointer_left_by_a_crash_still_locks(self) -> None:
        for ext in (".usda", ".abc"):
            self.publish(ext)
        before = lp.live_path(self.dest, BASE, ".usda").read_bytes()
        self.lock()
        lp.live_path(self.dest, BASE, ".usda").write_bytes(before)
        self.publish(".usda")
        self.assertEqual(self.live(".usda"), "v001")


class AtTheSameMoment(_Task):
    def test_a_publish_during_an_unlock_is_not_lost(self) -> None:
        self.publish(".abc", "one")
        self.lock()
        real_prepare = lp._prepare
        landed: list[tuple[Path, int]] = []
        busy: list[bool] = []

        def publish_meanwhile(*args) -> None:
            real_prepare(*args)
            if not busy:
                busy.append(True)  # the publish itself prepares a LIVE
                landed.append(self.publish(".abc", "two"))

        with mock.patch.object(lp, "_prepare", side_effect=publish_meanwhile):
            live_lock.unlock_live(self.dest, BASE, by="EVE")
        self.assertEqual((landed[0][1], self.live(".abc")), (2, "v002"))
        self.assertIsNone(lp.read_lock(self.dest))

    def test_publishes_against_a_lock(self) -> None:
        self.publish(".abc")
        publishes = [threading.Thread(target=self._publish_own, args=(number,)) for number in range(4)]
        for thread in publishes[:2]:
            thread.start()
        self.lock()
        for thread in publishes[2:]:
            thread.start()
        for thread in publishes:
            thread.join()
        self.assertEqual(self.live(".abc"), "v001")
        self.assertEqual(live_lock.read_state(self.dest, BASE).newest, "v005")
        self.assertEqual(list(self.dest.rglob(f"{lp.TMP_PREFIX}*")), [])

    def _publish_own(self, number: int) -> None:
        source = self.root / f"own{number}.abc"
        source.write_text(f"content {number}", encoding="utf-8")
        publish_into_layout(source, self.dest, BASE)

    def test_a_reader_waits_for_a_pointer_being_replaced(self) -> None:
        self.publish(".usda")
        real_open = open
        refusals = [PermissionError("replaced now"), PermissionError("replaced now")]

        def busy(path, *args, **kwargs):
            if refusals:
                raise refusals.pop()
            return real_open(path, *args, **kwargs)

        with mock.patch.object(usd_pointer, "open", side_effect=busy, create=True):
            self.assertEqual(self.live(".usda"), "v001")

        with (
            mock.patch.object(usd_pointer, "open", side_effect=PermissionError("held"), create=True),
            self.assertRaises(PermissionError),
        ):
            self.live(".usda")


if __name__ == "__main__":
    unittest.main()
