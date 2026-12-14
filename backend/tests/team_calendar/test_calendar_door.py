"""The calendar door plugs the FLUX repository, activity journal and archives into the flux_calendar brick."""

from __future__ import annotations

import unittest
from unittest import mock

from features.calendar import api as calendar


def ev(i, d, t, project="P", action="publish", user="adam"):
    return {"id": i, "date": d, "time": t, "user": user, "action": action, "project": project,
            "file": f"f{i}.usd", "dest_folder": ""}


class FakeRepository:
    def __init__(self, docs):
        self.docs = docs
        self.written = []

    def get(self, collection, doc_id):
        if collection == "feed_archive" and "broken" in doc_id:
            raise OSError("unreadable")
        return self.docs.get((collection, doc_id))

    def set(self, collection, doc_id, data):
        self.written.append((collection, doc_id, data))
        return True


class CalendarDoorTests(unittest.TestCase):
    def test_load_and_save_through_the_repository(self):
        repo = FakeRepository({("calendar", "P"): {"items": [{"id": "a"}]}})
        with mock.patch.object(calendar, "get_repository", return_value=repo):
            data = calendar.load_calendar("P")
            item = calendar.create_item(data, "adam", "Rig", "", "2026-10-05")
            calendar.save_calendar("P", data)
        self.assertEqual(item["status"], "accepted")
        self.assertEqual(repo.written[0][:2], ("calendar", "P"))
        self.assertEqual(len(repo.written[0][2]["items"]), 2)

    def test_publishes_read_hot_log_and_archives(self):
        hot = [ev("a", "2026-09-30", "10:00"), ev("b", "2026-10-02", "09:00")]
        archive_file = "archive/activite_202609.json"
        repo = FakeRepository({("feed_archive", archive_file): [ev("z", "2026-09-29", "18:00")]})

        def archive_path(stem, month):
            return f"archive/{stem}_{month}.json" if month == "202609" else f"archive/broken_{month}.json"

        with mock.patch.object(calendar, "get_all_events", return_value=hot) as events, \
                mock.patch.object(calendar, "get_activity_path", return_value="activite.json"), \
                mock.patch.object(calendar, "ARCHIVE_STEM_ACTIVITY", "activite"), \
                mock.patch.object(calendar, "get_archive_path", side_effect=archive_path), \
                mock.patch.object(calendar, "get_repository", return_value=repo), \
                self.assertLogs(calendar.log, "WARNING"):
            found = calendar.publishes_between("P", "2026-09-28", "2026-10-03")

        self.assertEqual([p["id"] for p in found], ["z", "a", "b"])
        self.assertEqual(events.call_args.kwargs["project"], "P")

    def test_no_root_lists_nothing(self):
        with mock.patch.object(calendar, "get_activity_path", side_effect=RuntimeError("FLUX_ROOT not set")):
            self.assertEqual(calendar.publishes_between("P", "2026-10-01", "2026-10-02"), [])


if __name__ == "__main__":
    unittest.main()
