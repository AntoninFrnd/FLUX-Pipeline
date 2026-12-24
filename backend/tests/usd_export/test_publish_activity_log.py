"""A USD publish leaves the same traces as any other publish: a note in modif_logs.json and an activity event."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import tokens_store
from dcc.houdini.houdini_usd_light_export import run_light_export
from features.usd_export import AnimData, LightAsset, SkeletonData, publish_light_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens

CLIP = "proj_char_david_anim_animation_main"
MOTION = {
    "joints": ["Root"],
    "times": [1.0, 2.0],
    "translations": [[(0, 0, 0)], [(1, 0, 0)]],
    "rotations": [[(0, 0, 0, 1)], [(0, 0, 0, 1)]],
    "scales": [[(1, 1, 1)], [(1, 1, 1)]],
}
HOUDINI_RUN = "dcc.houdini.houdini_client.run"


class UsdPublishLog(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["name"]["david"] = "char"
        tokens_store.save_tokens(self.project, tokens)

        activity = mock.patch("features.activity.api.log_publish")
        self.log_publish = activity.start()
        self.addCleanup(activity.stop)

    def test_light_publish_keeps_author_note_version_and_file(self) -> None:
        dest = self._publish_light(user="adam", description="new hands")

        self._assert_first_note(dest, CLIP, "adam", "new hands")
        self.log_publish.assert_called_once_with("adam", f"{CLIP}_v001.usda", "proj", dest_folder=dest)

    def test_houdini_light_publish_keeps_author_and_note(self) -> None:
        dest = self._variant_folder("anim", "animation")
        skeleton: dict[str, list[object]] = {"joints": [], "bind_transforms": [], "rest_transforms": []}
        extracted = {"asset": {"asset": "tmp", "skeleton": skeleton, "meshes": [], "anim": MOTION}}

        with mock.patch(HOUDINI_RUN, return_value={"ok": True, "result": extracted}):
            result = run_light_export(
                "david", str(self.project), str(dest), CLIP, fmt="usda", user="adam", description="new hands"
            )

        self.assertTrue(result["ok"], result)
        self._assert_first_note(dest, CLIP, "adam", "new hands")

    def test_a_failing_log_never_fails_the_publish(self) -> None:
        self.log_publish.side_effect = OSError("disk")

        dest = self._publish_light(user="", description="")

        self.assertTrue((dest / "v001" / f"{CLIP}.usda").is_file())

    def _publish_light(self, user: str, description: str) -> Path:
        dest = self._variant_folder("anim", "animation")
        still = SkeletonData(joints=[], bind_transforms=[], rest_transforms=[])
        publish_light_asset(
            LightAsset(asset="tmp", skeleton=still, anim=AnimData(**MOTION)),
            self.project,
            fmt="usda",
            dest_dir=dest,
            base_name=CLIP,
            user=user,
            description=description,
        )
        return dest

    def _variant_folder(self, step: str, task: str) -> Path:
        tokens = {"project": "proj", "type": "char", "name": "david", "step": step, "task": task, "variant": "main"}
        return layout.variant_dir(self.project, tokens)

    def _assert_first_note(self, dest: Path, base: str, user: str, description: str) -> None:
        """The artist's note comes before the ones the USD check may add."""
        note = json.loads((dest / "modif_logs.json").read_text(encoding="utf-8"))[0]
        found = (note["name"], note["version"], note["modification"], note["user"])
        self.assertEqual(found, (base, "v001", description, user))


if __name__ == "__main__":
    unittest.main()
