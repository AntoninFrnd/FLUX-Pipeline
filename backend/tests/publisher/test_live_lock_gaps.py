# test_live_lock_gaps.py - what a lock must not miss: Nuke sequences, versions being written, formats kept behind, .tx.

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from unittest import mock

from core.publish_store import live_lock, live_texture
from core.publish_store import live_pointer as lp
from core.publish_store.publish_layout import (
    discard_rendered_version,
    finalize_rendered_version,
    rendered_problem,
    reserve_layered_version,
    reserve_version,
)
from dcc.nuke import nuke_publish
from features.publisher.api import is_texture_source, live_lock_of
from dcc.texture_publish import conform_published
from routers import publish

from tests.publisher.test_live_lock import BASE, _Task


class NukeSequence(_Task):
    def render(self) -> dict:
        """Publish a sequence of two frames from a Nuke that writes them."""

        def write_frames(_code: str) -> dict:
            pattern = str(self.pattern)
            for frame in (1001, 1002):
                Path(pattern.replace("%04d", str(frame))).write_text("frame", encoding="utf-8")
            return {"ok": True}

        real_path = nuke_publish.build_nuke_output_path

        def remember(*args, **kwargs):
            self.pattern, version = real_path(*args, **kwargs)
            return self.pattern, version

        with (
            mock.patch("core.paths.get_project_path", return_value=self.root),
            mock.patch("core.publish_store.resolve.resolve_publish_path", return_value=self.dest),
            mock.patch("features.activity.api.log_publish"),
            mock.patch.object(nuke_publish, "build_nuke_output_path", side_effect=remember),
            mock.patch.object(nuke_publish.nuke_client, "run", side_effect=write_frames),
        ):
            return nuke_publish.publish_from_nuke("proj", BASE, ".exr", is_sequence=True, frame_range=(1001, 1002))

    def test_a_rendered_sequence_is_a_format_of_the_task(self) -> None:
        self.assertTrue(self.render()["ok"])
        self.assertEqual(self.pattern.name, f"{BASE}_v001.%04d.exr")
        self.publish(".mov")
        self.assertEqual(live_lock.read_state(self.dest, BASE).formats, ["exr", "mov"])

        self.lock("v001")
        reply = self.render()
        self.assertEqual(self.live(".exr"), "v001")
        self.assertEqual(live_lock_of([reply["path"]])["version"], "v001")
        live_lock.unlock_live(self.dest, BASE, by="EVE")
        self.assertEqual(self.live(".exr"), "v002")

    def test_a_refused_sequence_reserves_nothing(self) -> None:
        with (
            mock.patch("core.paths.get_project_path", return_value=self.root),
            mock.patch("core.publish_store.resolve.resolve_publish_path", return_value=self.dest),
        ):
            reply = nuke_publish.publish_from_nuke("proj", BASE, ".exr", is_sequence=True)
        self.assertFalse(reply["ok"])
        self.assertFalse((self.dest / "v001").exists())


class BeingWritten(_Task):
    def start(self, ext: str, text: str = "partial") -> int:
        number = reserve_version(self.dest, BASE, ext)
        self.write_version(f"v{number:03d}/{BASE}_v{number:03d}{ext}", text)
        return number

    def test_neither_newest_nor_lock_nor_unlock_takes_it(self) -> None:
        self.publish(".abc")
        self.lock("v001")
        number = self.start(".abc")
        self.assertEqual(live_lock.read_state(self.dest, BASE).newest, "v001")
        with self.assertRaisesRegex(ValueError, "v002 n'est pas terminée"):
            self.lock("v002")

        live_lock.unlock_live(self.dest, BASE, by="EVE")
        self.assertEqual(self.live(".abc"), "v001")

        finalize_rendered_version(self.dest, BASE, ".abc", number)
        self.assertEqual((self.live(".abc"), live_lock.read_state(self.dest, BASE).newest), ("v002", "v002"))
        self.assertEqual(list(self.dest.rglob(f"{lp.TMP_PREFIX}*")), [])

    def test_a_finished_version_waits_for_the_unlock(self) -> None:
        self.publish(".abc")
        self.lock("v001")
        finalize_rendered_version(self.dest, BASE, ".abc", self.start(".abc"))
        self.assertEqual((self.live(".abc"), live_lock.read_state(self.dest, BASE).newest), ("v001", "v002"))

    def test_the_other_formats_of_the_version_count(self) -> None:
        self.start(".exr")
        self.publish(".mov")
        self.assertEqual(live_lock.read_state(self.dest, BASE).formats, ["mov"])

    def test_a_crash_leaves_a_version_that_blocks_nobody(self) -> None:
        """The writer is gone, its half file stays: never taken, and the next publishes go past it."""
        self.publish(".abc")
        self.start(".abc")
        self.assertEqual(self.publish(".abc")[1], 3)
        self.assertEqual(reserve_version(self.dest, BASE, ".abc"), 4)
        self.lock("v003")
        live_lock.unlock_live(self.dest, BASE, by="EVE")
        self.assertEqual(self.live(".abc"), "v003")

    def test_a_layered_usd(self) -> None:
        self.publish(".abc")
        number = reserve_layered_version(self.dest, BASE)
        root = self.write_version(f"v{number:03d}/{BASE}.usda")
        self.assertEqual(live_lock.read_state(self.dest, BASE).formats, ["abc"])
        lp.write_live(self.dest, BASE, ".usda", root.parent, number, lp.MODE_LAYER, layer_target=f"v002/{root.name}")
        self.assertEqual(live_lock.read_state(self.dest, BASE).formats, ["abc", "usda"])

    def test_two_writers_never_share_a_number(self) -> None:
        self.assertEqual([reserve_version(self.dest, BASE, ".exr") for _ in range(3)], [1, 2, 3])
        self.assertEqual(self.publish(".exr")[1], 4)

        self.dest = self.root / "same_moment"
        with mock.patch("core.publish_store.publish_layout.highest_sequence_version", return_value=0):
            self.assertEqual([reserve_layered_version(self.dest, BASE) for _ in range(2)], [1, 2])

    def test_a_writer_that_wrote_nothing(self) -> None:
        for is_sequence in (False, True):
            with self.subTest(is_sequence=is_sequence):
                number = reserve_version(self.dest, BASE, ".exr")
                self.assertIsNone(finalize_rendered_version(self.dest, BASE, ".exr", number, is_sequence=is_sequence))
                self.assertIn("aucun fichier", rendered_problem(self.dest, BASE, ".exr", number, is_sequence=is_sequence))
                self.assertFalse(self.dest.exists())

    def test_a_failed_file_still_held_stays_unfinished(self) -> None:
        self.publish(".abc")
        number = self.start(".abc")
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("held by the software")):
            discard_rendered_version(self.dest, BASE, ".abc", number)
        self.assertEqual(live_lock.read_state(self.dest, BASE).newest, "v001")

        frames = reserve_version(self.dest, BASE, ".exr")
        self.write_version(f"v{frames:03d}/{BASE}_v{frames:03d}.1001.exr")
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("held by the software")):
            discard_rendered_version(self.dest, BASE, ".exr", frames, is_sequence=True)
        self.assertEqual(live_lock.read_state(self.dest, BASE).formats, ["abc"])


    def test_a_failed_sequence_leaves_the_other_formats(self) -> None:
        self.publish(".abc")
        self.publish(".exr")
        folder = self.dest / "v002"
        number = reserve_version(self.dest, BASE, ".exr")
        self.assertEqual(number, 2)
        self.write_version(f"v002/{BASE}_v002.1001.exr")
        self.write_version(f"v002/{BASE}_v002.abc")

        discard_rendered_version(self.dest, BASE, ".exr", number, is_sequence=True)
        self.assertEqual([path.name for path in folder.iterdir()], [f"{BASE}_v002.abc"])


class KeptBehind(_Task):
    def test_each_format_answers_for_itself(self) -> None:
        for ext, count in ((".usda", 3), (".abc", 2)):
            for _ in range(count):
                self.publish(ext)
        self.lock("v003", accept_missing=True)
        path, number = self.publish(".abc")
        self.assertEqual((number, self.live(".abc")), (3, "v002"))
        self.assertEqual(live_lock_of([path]), {"version": "v002", "by": "EVE", "reason": "v002 is broken"})

    def test_a_format_already_on_the_locked_version_is_not_behind(self) -> None:
        path = self.publish(".usda")[0]
        self.lock("v001")
        self.assertIsNone(live_lock_of([path, self.dest / "v001" / f"{BASE}_v001.usda"]))

    def test_names_that_are_not_a_file(self) -> None:
        """What the writers answer for a sequence: a frame pattern, or the folder of the tiles."""
        for number in (1, 2):
            label = f"v{number:03d}"
            self.write_version(f"{label}/{BASE}_{label}.1001.exr", "tile")
            finalize_rendered_version(
                self.dest, BASE, ".exr", number, is_sequence=True, pattern=f"{BASE}_{label}.<UDIM>.exr"
            )
            if number == 1:
                self.lock("v001")
        for token in ("%04d", "$F4", "<UDIM>", "####"):
            self.assertIsNotNone(live_lock_of([self.dest / "v002" / f"{BASE}_v002.{token}.exr"]), token)
            self.assertIsNone(live_lock_of([self.dest / "v001" / f"{BASE}_v001.{token}.exr"]), token)
        self.assertIsNotNone(live_lock_of([self.dest / "v002"]))
        self.assertIsNone(live_lock_of([self.dest / "v001"]))

    def test_an_element_and_a_layered_usd(self) -> None:
        for number in (1, 2):
            label = f"v{number:03d}"
            element = self.write_version(f"{label}/{BASE}_{label}_hero01.usda")
            root = self.write_version(f"{label}/{BASE}.usd")
            lp.write_live(self.dest, BASE, "_hero01.usda", element, number, lp.MODE_LAYER)
            lp.write_live(
                self.dest, BASE, ".usd", root.parent, number, lp.MODE_LAYER, layer_target=f"{label}/{root.name}"
            )
            if number == 1:
                self.assertIsNone(live_lock_of([element, root]))
                self.lock("v001")
        self.assertEqual(live_lock_of([element])["version"], "v001")
        self.assertEqual(live_lock_of([root])["version"], "v001")


class Conformed(_Task):
    """The .tx made from a published texture."""

    def publish_texture(self, text: str, conform: bool = True) -> list[str] | None:
        dest = self.publish(".exr", text)[0]

        def convert(source: Path, **_options) -> dict | None:
            if not conform:
                return None
            tx = Path(source).with_suffix(".tx")
            tx.write_text(f"tx of {Path(source).read_text(encoding='utf-8')}", encoding="utf-8")
            return {"tx_paths": [str(tx)]}

        with (
            mock.patch("flux_actions.runner.run_conform_texture_action", side_effect=convert),
            mock.patch("flux_actions.switch.conform_tx_enabled", return_value=True),
        ):
            return self.conform(dest)

    def conform(self, dest: Path) -> list[str] | None:
        """What the publish route does after its publish."""

        async def after_publish() -> list[str] | None:
            return await publish._maybe_conform_texture(dest, asyncio.get_running_loop())

        return asyncio.run(after_publish())

    def live_text(self, ext: str) -> str | None:
        path = lp.live_path(self.dest, BASE, ext)
        return path.read_text(encoding="utf-8") if path.exists() else None

    def assert_live(self, text: str) -> None:
        self.assertEqual((self.live_text(".exr"), self.live_text(".tx")), (text, f"tx of {text}"))

    def test_it_belongs_to_its_version_and_follows_live(self) -> None:
        self.assertEqual(self.publish_texture("one"), [str(lp.live_path(self.dest, BASE, ".tx"))])
        self.assertTrue((self.dest / "v001" / f"{BASE}_v001.tx").is_file())
        self.publish_texture("two")
        self.assert_live("two")

        self.lock("v001")
        self.assert_live("one")
        self.assertEqual(self.publish_texture("three"), [str(self.dest / "v003" / f"{BASE}_v003.tx")])
        self.assert_live("one")
        self.assertEqual(live_lock.read_state(self.dest, BASE).formats, ["exr"])
        self.lock("v003")
        self.assert_live("three")
        self.lock("v002")
        live_lock.unlock_live(self.dest, BASE, by="EVE")
        self.assert_live("three")
        self.assertIsNone(lp.read_lock(self.dest))

    def test_no_tx_is_better_than_the_one_of_another_version(self) -> None:
        self.publish_texture("one")
        self.assertIsNone(self.publish_texture("two", conform=False))
        self.assertEqual((self.live_text(".exr"), self.live_text(".tx")), ("two", None))
        self.lock("v001")
        self.assert_live("one")
        live_lock.unlock_live(self.dest, BASE, by="EVE")
        self.assertEqual((self.live_text(".exr"), self.live_text(".tx")), ("two", None))

    def test_a_lock_that_fails_puts_the_removed_tx_back(self) -> None:
        self.publish(".exr", "one")
        self.publish_texture("two")
        self.publish(".mov")
        before = self.live_files()
        with mock.patch.object(lp, "write_json", return_value=False), self.assertRaises(OSError):
            self.lock("v001")
        self.assertEqual(self.live_files(), before)

    def test_a_lock_set_during_the_conversion_gets_the_tx(self) -> None:
        self.publish(".exr", "one")
        self.lock("v001")
        self.write_version(f"v001/{BASE}_v001.tx", "tx of one")
        live_texture.follow_texture(self.dest, BASE, ".exr", user="adam")
        self.assert_live("one")
        self.assertEqual(lp.read_lock(self.dest).reason, "v002 is broken")

    def test_a_tx_published_alone_is_a_format(self) -> None:
        for _ in range(2):
            self.publish(".tx")
        self.assertEqual(live_lock.read_state(self.dest, BASE).formats, ["tx"])
        self.lock("v001")
        self.assertEqual(self.live(".tx"), "v001")

    def test_an_image_never_takes_the_number_of_a_tx_published_alone(self) -> None:
        alone = self.publish(".tx", "alone")
        self.publish_texture("one")
        self.assertEqual((alone[1], self.live(".exr"), self.publish(".tx")[1]), (1, "v002", 3))
        self.assertEqual((self.dest / "v001" / f"{BASE}_v001.tx").read_text(encoding="utf-8"), "alone")

    def test_the_tiles_of_a_udim_map(self) -> None:
        for ext in (".exr", ".tx"):
            self.write_version(f"v001/{BASE}_v001.1001{ext}", "tile")
        finalize_rendered_version(self.dest, BASE, ".exr", 1, is_sequence=True, pattern=f"{BASE}_v001.<UDIM>.exr")
        self.assertEqual(live_lock.read_state(self.dest, BASE).formats, ["exr"])
        self.lock("v001")
        self.assertIsNone(self.live(".tx"))

    def test_the_same_images_as_the_conversion(self) -> None:
        from flux_publisher.core.textures import IMAGE_EXTENSIONS

        self.assertEqual(live_texture.TEXTURE_EXTS, IMAGE_EXTENSIONS)
        self.assertFalse(is_texture_source(Path("map.tx")))


class ConformedByATexturingBridge(Conformed):
    """The same .tx, made by the Painter, Mari and Designer publishes."""

    def conform(self, dest: Path) -> list[str] | None:
        return conform_published([str(dest)], "Painter") or None



if __name__ == "__main__":
    unittest.main()
