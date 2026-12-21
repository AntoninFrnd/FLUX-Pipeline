# Render Work <-> Production Timeline (2026-10-10): three-way compare scene / base version / Production. Houdini edits
# are pushed at Save, Timeline edits pulled at opening, both sides changed = conflict, unknown shot = create, new
# Timeline shot = missing block. The Timeline lookups are a small fake here; FLUX plugs in features.production.

from __future__ import annotations

import unittest

from flux_houdini_work.core import render_sync as rsync


class FakeTimeline:
    """Sequences and shots matched by lower-case name, like the Production planning."""

    def find_sequence(self, production, name):
        return next((s for s in production["sequences"] if s["name"].lower() == name.lower()), None)

    def find_shot(self, production, seq_id, name):
        rows = production["shots"]
        return next((s for s in rows if s["seq_id"] == seq_id and s["name"].lower() == name.lower()), None)

    def add_shot(self, production, seq_id, name, origin="user"):
        order = len([s for s in production["shots"] if s["seq_id"] == seq_id])
        shot = {"seq_id": seq_id, "name": name, "order": order, "origin": origin}
        production["shots"].append(shot)
        return shot


TIMELINE = FakeTimeline()


def _production(**ranges):
    data = {"sequences": [{"id": "s1", "name": "seq010"}], "shots": []}
    for name, frames in ranges.items():
        shot = TIMELINE.add_shot(data, "s1", name)
        if frames:
            shot["frame_start"], shot["frame_end"] = frames
    return data


def _blocks(**ranges):
    return [
        {"block": f"shot{i + 1:03d}", "shot": name, "range": list(frames) if frames else None}
        for i, (name, frames) in enumerate(ranges.items())
    ]


class Plan(unittest.TestCase):
    def test_houdini_edit_is_pushed_timeline_edit_is_pulled(self):
        base = _blocks(sh010=(1001, 1040), sh020=(1001, 1050))
        scene = _blocks(sh010=(1001, 1099), sh020=(1001, 1050))
        prod = _production(sh010=(1001, 1040), sh020=(1001, 1077))
        got = rsync.plan(TIMELINE, scene, base, prod, "seq010")
        self.assertEqual(got["push"], [{"block": "shot001", "shot": "sh010", "range": [1001, 1099]}])
        self.assertEqual(got["pull"], [{"block": "shot002", "shot": "sh020", "range": [1001, 1077]}])
        self.assertEqual((got["conflicts"], got["create"], got["missing"]), ([], [], []))

    def test_both_sides_changed_is_a_conflict(self):
        got = rsync.plan(
            TIMELINE,
            _blocks(sh010=(1001, 1099)),
            _blocks(sh010=(1001, 1040)),
            _production(sh010=(1001, 1077)),
            "seq010",
        )
        conflict = {"block": "shot001", "shot": "sh010", "houdini": [1001, 1099], "flux": [1001, 1077]}
        self.assertEqual(got["conflicts"], [conflict])

    def test_new_shots_both_ways_and_unresolved_ranges(self):
        got = rsync.plan(
            TIMELINE,
            _blocks(sh010=(1001, 1040), sh060=(1001, 1012)),
            _blocks(sh010=(1001, 1040)),
            _production(sh010=(1001, 1040), sh050=(1001, 1033)),
            "seq010",
        )
        self.assertEqual(got["create"], [{"block": "shot002", "shot": "sh060", "range": [1001, 1012]}])
        self.assertEqual(got["missing"], [{"shot": "sh050", "range": [1001, 1033]}])
        unresolved = rsync.plan(
            TIMELINE, _blocks(sh010=(1, 0)), _blocks(sh010=(1001, 1040)), _production(sh010=(1001, 1040)), "seq010"
        )
        self.assertEqual(unresolved["push"] + unresolved["conflicts"], [])
        no_base = rsync.plan(TIMELINE, _blocks(sh010=(1001, 1099)), None, _production(sh010=(1001, 1040)), "seq010")
        self.assertEqual(no_base["pull"], [{"block": "shot001", "shot": "sh010", "range": [1001, 1040]}])

    def test_ranges_follow_the_timeline_order_and_skip_bad_rows(self):
        prod = _production(sh020=(1001, 1010), sh010=None)
        prod["shots"][0]["order"], prod["shots"][1]["order"] = 2, 1
        prod["shots"].append("not a shot")
        self.assertEqual(
            list(rsync.production_ranges(TIMELINE, prod, "seq010").items()), [("sh010", None), ("sh020", (1001, 1010))]
        )
        self.assertEqual(rsync.production_ranges(TIMELINE, prod, "seq999"), {})


class Apply(unittest.TestCase):
    def test_push_and_create_respect_locks(self):
        prod = _production(sh010=(1001, 1040), sh020=(1001, 1050))
        TIMELINE.find_shot(prod, "s1", "sh020")["locked"] = {"by": "tom", "at": "x"}
        push = [{"shot": "sh010", "range": [1001, 1099]}, {"shot": "sh020", "range": [1001, 1111]}]
        create = [{"shot": "sh060", "range": [1001, 1012]}, {"shot": "sh070", "range": [5, 1]}]
        done = rsync.apply(TIMELINE, prod, "seq010", push, create)
        self.assertEqual(done, {"updated": ["sh010"], "created": ["sh060"], "locked": ["sh020"]})
        self.assertEqual(TIMELINE.find_shot(prod, "s1", "sh020")["frame_end"], 1050)
        created = TIMELINE.find_shot(prod, "s1", "sh060")
        self.assertEqual((created["frame_start"], created["frame_end"], created["origin"]), (1001, 1012, "houdini"))
        self.assertIsNone(TIMELINE.find_shot(prod, "s1", "sh070"))

    def test_unknown_sequence_is_refused(self):
        with self.assertRaises(ValueError):
            rsync.apply(TIMELINE, _production(), "seq999", [], [])


if __name__ == "__main__":
    unittest.main()
