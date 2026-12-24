# test_live_lock_gaps.py - what a lock must not miss: Nuke sequences, versions being written, formats kept behind, .tx.

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from core.publish_store import live_lock
from dcc.nuke import nuke_publish
from features.publisher.api import live_lock_of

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


if __name__ == "__main__":
    unittest.main()
