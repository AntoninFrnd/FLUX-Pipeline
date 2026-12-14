"""Publishes of a project between two dates: hot journal plus the archives of the months shown."""

from __future__ import annotations

import unittest

from flux_calendar.core.publishes import months_between
from flux_calendar.services.publish_history import publishes_between


def event(event_id, day, time, project="P", action="publish", user="adam"):
    return {
        "id": event_id,
        "date": day,
        "time": time,
        "user": user,
        "action": action,
        "project": project,
        "file": f"f{event_id}.usd",
        "dest_folder": "",
    }


class FakeJournal:
    def __init__(self, recent, archives, rooted=True):
        self._recent = recent
        self._archives = archives
        self._rooted = rooted
        self.months = []

    def recent(self, project):
        if not self._rooted:
            raise RuntimeError("FLUX_ROOT not set")
        return self._recent

    def archived(self, month):
        self.months.append(month)
        return self._archives.get(month, [])


class PublishesTests(unittest.TestCase):
    def test_range_project_action_and_dedup(self):
        recent = [
            event("a", "2026-09-30", "10:00"),
            event("b", "2026-10-02", "09:00"),
            event("c", "2026-09-30", "11:00", project="Q"),
            event("d", "2026-09-30", "12:00", action="import"),
            event("e", "2026-10-09", "08:00"),
        ]
        archives = {"202609": [event("z", "2026-09-29", "18:00"), event("a", "2026-09-30", "10:00")]}
        journal = FakeJournal(recent, archives)

        found = publishes_between(journal, "P", "2026-10-03", "2026-09-28")

        self.assertEqual([publish["id"] for publish in found], ["z", "a", "b"])
        self.assertEqual(found[0]["user"], "adam")
        self.assertEqual(journal.months, ["202609", "202610"])

    def test_months_and_bad_range(self):
        self.assertEqual(months_between("2026-12-30", "2027-01-02"), ["202612", "202701"])
        with self.assertRaises(ValueError):
            publishes_between(FakeJournal([], {}), "P", "2020-01-01", "2026-01-01")
        with self.assertRaises(ValueError):
            publishes_between(FakeJournal([], {}), "P", "demain", "2026-01-01")

    def test_no_root_yet_lists_nothing(self):
        self.assertEqual(publishes_between(FakeJournal([], {}, rooted=False), "P", "2026-10-01", "2026-10-02"), [])


if __name__ == "__main__":
    unittest.main()
