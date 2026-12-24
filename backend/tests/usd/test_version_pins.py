"""The pins file of a USD file: what it freezes, and what it refuses."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.publish_store import live_pointer
from features.usd.version_pins import missing_pins, write_pins
from flux_usd import UsdFileError

HERO = '#usda 1.0\n(\n    defaultPrim = "hero"\n)\ndef Xform "hero"\n{\n}\n'
SHOT = """#usda 1.0
def "hero" (
    variants = {
        string rig = "light"
    }
    prepend variantSets = "rig"
)
{
    variantSet "rig" = {
        "full" (
            prepend references = @../model/live/hero_live.usda@
        ) {
        }
        "light" {
        }
    }
}
"""


class VersionPinsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.shot = self.root / "shot" / "shot.usda"
        self.pins = self.shot.with_name("pins.json")
        self.shot.parent.mkdir()
        self.shot.write_text(SHOT, encoding="utf-8")

    def publish(self):
        source = self.root / "hero.usda"
        source.write_text(HERO, encoding="utf-8")
        model = self.root / "model"
        file, number = live_pointer.write_version(source, model, "hero", ".usda", 1)
        live_pointer.write_live(model, "hero", ".usda", file, number, live_pointer.MODE_LAYER)
        return file

    def test_pins_stay_on_the_version_of_the_day(self):
        first = self.publish()
        pins = write_pins(self.shot, self.pins)
        self.publish()
        self.assertEqual(pins, {"../model/live/hero_live.usda": "../model/v001/hero_v001.usda"})
        self.assertEqual(json.loads(self.pins.read_text(encoding="utf-8")), {"pins": pins})
        self.assertEqual(missing_pins(self.pins), [])

        first.unlink()
        self.assertEqual(missing_pins(self.pins), ["../model/v001/hero_v001.usda"])

    def test_a_live_without_its_version_is_refused(self):
        live = self.root / "model" / "live" / "hero_live.usda"
        live.parent.mkdir(parents=True)
        live.write_text(HERO, encoding="utf-8")
        with self.assertRaises(UsdFileError):
            write_pins(self.shot, self.pins)
        self.assertFalse(self.pins.exists())

    def test_unreadable_files_are_refused(self):
        with self.assertRaises(UsdFileError):
            write_pins(self.root / "nothing.usda", self.pins)
        self.pins.write_text("[]", encoding="utf-8")
        with self.assertRaises(UsdFileError):
            missing_pins(self.pins)


if __name__ == "__main__":
    unittest.main()
