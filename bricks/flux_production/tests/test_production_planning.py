"""Planning edits: a shotboard idea sent to Production becomes a 'retake' comment (ADR 0083)."""

from __future__ import annotations

import unittest

from flux_production.core import planning as store


def _prod():
    return {
        "sequences": [{"id": "s1", "name": "010", "steps": [{"id": "t1", "name": "layout"}]}],
        "shots": [
            {
                "id": "h1",
                "seq_id": "s1",
                "name": "0010",
                "inherit_steps": True,
                "steps": [{"id": "t2", "name": "anim"}],
                "step_details": {"anim": {"comments": [{"id": "c_old", "text": "old", "kind": "note"}]}},
                "locked": {"by": "adam", "at": "2026-10-30"},
            }
        ],
    }


class ShotRetake(unittest.TestCase):
    def test_appended_to_the_existing_detail_key(self):
        p = _prod()
        c = store.add_shot_retake_comment(p, "010", "0010", "ANIM", "  bigger arc  ", "bob", "2026-10-30", "10:00")
        self.assertEqual((c["kind"], c["text"], c["author"]), ("retake", "bigger arc", "bob"))
        comments = p["shots"][0]["step_details"]["anim"]["comments"]
        self.assertEqual([x["id"] for x in comments], ["c_old", c["id"]])

    def test_inherited_step_and_new_key(self):
        p = _prod()
        store.add_shot_retake_comment(p, "010", "0010", "layout", "x", "bob", "2026-10-30", "10:00")
        self.assertEqual(p["shots"][0]["step_details"]["layout"]["comments"][0]["kind"], "retake")
        p["shots"][0]["inherit_steps"] = False
        with self.assertRaises(ValueError):
            store.add_shot_retake_comment(p, "010", "0010", "layout", "x", "bob", "2026-10-30", "10:00")

    def test_the_step_goes_to_retake_and_keeps_its_other_fields(self):
        p = _prod()
        p["shots"][0]["step_details"]["anim"].update(status="WFA", assignee="LEA", notes="keep")
        store.add_shot_retake_comment(p, "010", "0010", "anim", "x", "bob", "2026-10-30", "10:00")
        detail = p["shots"][0]["step_details"]["anim"]
        self.assertEqual((detail["status"], detail["assignee"], detail["notes"]), ("RTK", "LEA", "keep"))

    def test_a_department_without_the_retake_status_keeps_its_own(self):
        p = _prod()
        p["tracking"] = {"departments": [{"scope": "shot", "step_tokens": ["anim"], "statuses": ["TODO", "WIP"]}]}
        p["shots"][0]["step_details"]["anim"]["status"] = "WIP"
        store.add_shot_retake_comment(p, "010", "0010", "anim", "x", "bob", "2026-10-30", "10:00")
        self.assertEqual(p["shots"][0]["step_details"]["anim"]["status"], "WIP")

    def test_unknown_shot_step_or_empty(self):
        p = _prod()
        for seq, shot, step, text in (
            ("999", "0010", "anim", "x"),
            ("010", "9999", "anim", "x"),
            ("010", "0010", "comp", "x"),
            ("010", "0010", "anim", "  "),
        ):
            with self.assertRaises(ValueError):
                store.add_shot_retake_comment(p, seq, shot, step, text, "bob", "2026-10-30", "10:00")


if __name__ == "__main__":
    unittest.main()
