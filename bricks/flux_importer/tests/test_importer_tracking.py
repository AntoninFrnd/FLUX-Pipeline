"""X4 (ADR 0017): FLUX imports follow LIVE, a vNNN import stays frozen."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from flux_importer import is_frozen, plan_updates, source_stamp, summary


class ImportTracking(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name)
        self.live = self.project / "assets/chara/DINGO/usd/DINGO_LIVE.usda"
        self.frozen = self.project / "assets/chara/DINGO/usd/DINGO_v003/DINGO.usda"
        for file in (self.live, self.frozen):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("#usda 1.0\n", encoding="utf-8")

    def _item(self, rel, stamp, node="|DINGO", mode="import"):
        return {"node": node, "project": "P", "source": rel, "stamp": stamp, "mode": mode}

    def test_statuses(self):
        live_rel = "assets/chara/DINGO/usd/DINGO_LIVE.usda"
        stamp = source_stamp(self.live)
        items = [
            self._item(live_rel, stamp, "|A"),
            self._item(live_rel, "old", "|B"),
            self._item("assets/chara/DINGO/usd/DINGO_v003/DINGO.usda", "old", "|C"),
            self._item("assets/chara/GONE/usd/GONE_LIVE.usda", "x", "|D"),
            {"node": "|E", "project": "OTHER", "source": live_rel, "stamp": stamp},
        ]
        plan = plan_updates(items, {"P": self.project})
        self.assertEqual([p["status"] for p in plan], ["current", "update", "frozen", "missing", "missing"])
        self.assertEqual(plan[1]["stamp"], stamp)
        self.assertEqual(plan[4]["mode"], "")

    def test_a_republish_changes_the_stamp(self):
        before = source_stamp(self.live)
        time.sleep(0.01)
        self.live.write_text("#usda 1.0\n# v004\n", encoding="utf-8")
        os.utime(self.live, None)
        self.assertNotEqual(source_stamp(self.live), before)
        self.assertEqual(source_stamp(self.project / "nope.usda"), "")

    def test_frozen_names(self):
        self.assertTrue(is_frozen("a/CHAR_GEO_X_null_v012/CHAR_GEO_X_null.usda"))
        self.assertTrue(is_frozen("a\\X_v003.abc"))
        self.assertFalse(is_frozen("a/CHAR_GEO_X_null_LIVE.abc"))
        self.assertFalse(is_frozen("assets/chara/DINGO/usd/DINGO_LIVE.usda"))

    def test_summary(self):
        self.assertEqual(summary([], 0, []), "Aucun import FLUX dans la scene")
        plan = [{"status": "updated"}, {"status": "current"}, {"status": "frozen"}]
        self.assertEqual(summary(plan, 1, []), "Imports FLUX : 1 mis a jour, 1 deja a jour, 1 figes (vNNN)")
        self.assertNotIn("\N{EM DASH}", summary(plan, 0, ["DINGO"]))
        self.assertIn("1 en echec : DINGO", summary([{"status": "missing"}], 0, ["DINGO"]))


if __name__ == "__main__":
    unittest.main()
