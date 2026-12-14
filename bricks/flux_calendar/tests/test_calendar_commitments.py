"""Commitments, proposals and answers of the team calendar."""

from __future__ import annotations

import unittest

from flux_calendar.core import commitments as cal
from flux_calendar.core.errors import CalendarError, CalendarForbidden
from flux_calendar.core.ports import plain_same_user as same


def _doc():
    return {"items": []}


class CommitmentTests(unittest.TestCase):
    def test_own_commitment_is_accepted(self):
        item = cal.create_item(_doc(), "adam", "Rig horse", "", "2026-10-05", "2026-10-09", "", "", same)
        self.assertEqual((item["owner"], item["status"]), ("adam", "accepted"))

    def test_bad_dates_and_empty_title_are_refused(self):
        with self.assertRaises(CalendarError):
            cal.create_item(_doc(), "adam", "x", "adam", "2026-10-09", "2026-10-05", "", "", same)
        with self.assertRaises(CalendarError):
            cal.create_item(_doc(), "adam", "x", "adam", "demain", None, "", "", same)
        with self.assertRaises(CalendarError):
            cal.create_item(_doc(), "adam", "  ", "adam", "2026-10-09", None, "", "", same)

    def test_single_day_when_no_end(self):
        item = cal.create_item(_doc(), "adam", "x", "adam", "2026-10-05", None, "", "", same)
        self.assertEqual(item["end"], "2026-10-05")

    def test_document_defaults(self):
        self.assertEqual(cal.with_defaults(None), {"items": [], "version": cal.SCHEMA_VERSION})
        self.assertEqual(len(cal.with_defaults({"items": [{"id": "a"}]})["items"]), 1)


class ProposalTests(unittest.TestCase):
    def setUp(self):
        self.doc = _doc()
        self.item = cal.create_item(self.doc, "adam", "Anim SHOT010", "milo", "2026-10-05", "2026-10-07", "", "", same)

    def test_proposal_to_someone_else(self):
        self.assertEqual((self.item["status"], self.item["created_by"]), ("proposed", "adam"))

    def test_only_the_owner_answers(self):
        with self.assertRaises(CalendarForbidden):
            cal.respond(self.doc, self.item["id"], "adam", "accept", None, None, same)
        cal.respond(self.doc, self.item["id"], "Milo", "accept", None, None, same)
        self.assertEqual(self.item["status"], "accepted")

    def test_renamed_owner_answers_through_the_port(self):
        def renamed(first, second):
            return {first.upper(), second.upper()} <= {"MILO", "MILO_B"}

        cal.respond(self.doc, self.item["id"], "milo_b", "accept", None, None, renamed)
        self.assertEqual(self.item["status"], "accepted")

    def test_postpone_moves_later_and_accepts(self):
        cal.respond(self.doc, self.item["id"], "milo", "postpone", "2026-10-12", "2026-10-14", same)
        self.assertEqual(
            (self.item["start"], self.item["end"], self.item["status"]), ("2026-10-12", "2026-10-14", "accepted")
        )
        with self.assertRaises(CalendarError):
            cal.respond(self.doc, self.item["id"], "milo", "postpone", "2026-10-01", "2026-10-02", same)

    def test_decline_and_unknown_answer(self):
        with self.assertRaises(CalendarError):
            cal.respond(self.doc, self.item["id"], "milo", "maybe", None, None, same)
        cal.respond(self.doc, self.item["id"], "milo", "decline", None, None, same)
        self.assertEqual(self.item["status"], "declined")
        self.assertEqual([line["action"] for line in self.item["history"]], ["propose", "decline"])

    def test_author_edits_only_while_proposed(self):
        cal.update_item(self.doc, self.item["id"], "adam", same, title="Anim SHOT010 blocking")
        self.assertEqual(self.item["title"], "Anim SHOT010 blocking")
        cal.respond(self.doc, self.item["id"], "milo", "accept", None, None, same)
        with self.assertRaises(CalendarForbidden):
            cal.update_item(self.doc, self.item["id"], "adam", same, start="2026-10-20")

    def test_move_is_recorded(self):
        cal.update_item(self.doc, self.item["id"], "milo", same, start="2026-10-06", end="2026-10-08")
        self.assertEqual(self.item["history"][-1]["action"], "move")

    def test_progress_needs_an_answer_first(self):
        with self.assertRaises(CalendarError):
            cal.update_item(self.doc, self.item["id"], "milo", same, status="in_progress")
        cal.respond(self.doc, self.item["id"], "milo", "accept", None, None, same)
        cal.update_item(self.doc, self.item["id"], "milo", same, status="in_progress")
        self.assertEqual(self.item["status"], "in_progress")
        self.assertEqual(self.item["history"][-1]["action"], "start")

    def test_owner_marks_done_and_either_deletes(self):
        cal.respond(self.doc, self.item["id"], "milo", "accept", None, None, same)
        cal.update_item(self.doc, self.item["id"], "milo", same, status="done")
        self.assertEqual(self.item["status"], "done")
        with self.assertRaises(CalendarForbidden):
            cal.delete_item(self.doc, self.item["id"], "dorian", same)
        cal.delete_item(self.doc, self.item["id"], "adam", same)
        self.assertEqual(self.doc["items"], [])

    def test_unknown_item(self):
        with self.assertRaises(CalendarError):
            cal.delete_item(self.doc, "cal_nope", "adam", same)


if __name__ == "__main__":
    unittest.main()
