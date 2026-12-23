# test_alias_readers.py - readers show / compare a renamed artist under the current name.
#
# Logs are never rewritten on rename: chat, mentions, activity, calendar and production
# readers map stored names through the accounts' alias table. Runs on a temp FLUX_ROOT.

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core.json_manager as jm
from core.repository_factory import get_repository
from features.activity import api as activity
from features.calendar import api as calendar
from features.production.api import resolve_production_doc

from tests.repository._backend import setUpModule, tearDownModule  # noqa: E402,F401


class AliasReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp())
        self.users = self._tmp / "user_spec"
        self.users.mkdir()
        self.projects = self._tmp / "DOSSIER_PROJETS"
        (self.projects / "ALPHA").mkdir(parents=True)
        (self._tmp / "config").mkdir()
        self.mentions = self._tmp / "config" / "chatMentions.json"
        self.activity = self._tmp / "config" / "activite.json"
        jm.invalidate_cache()
        patches = [
            mock.patch("core.paths.get_users_dir", return_value=self.users),
            mock.patch("core.paths.get_project_chat_path", lambda name: self.projects / name / "teamChat.json"),
            mock.patch("core.paths.get_mentions_path", lambda: self.mentions),
            mock.patch.object(activity, "get_user_list", lambda: ["NEW", "BOB"]),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self._tmp, ignore_errors=True)
        # OLD was renamed NEW: the table the accounts write on rename.
        (self._tmp / "config" / "user_aliases.json").write_text(json.dumps({"aliases": {"OLD": "NEW"}}), "utf-8")

    def test_chat_message_by_old_shows_new(self):
        activity.send_message("OLD", "hello", project="ALPHA")
        self.assertEqual([m["user"] for m in activity.get_messages(project="ALPHA")], ["NEW"])

    def test_mention_to_old_is_found_by_new(self):
        # @OLD is typed after the rename: it reaches the current name.
        activity.send_message("BOB", "ping @OLD", project="ALPHA")
        mentions = activity.get_mentions("NEW", path=self.mentions)
        self.assertEqual(len(mentions), 1)
        self.assertEqual(mentions[0]["to_user"], "NEW")
        # A mention stored under the old name before the rename is found too.
        get_repository().append_log("mentions_log", str(self.mentions), [
            {"id": "x1", "to_user": "OLD", "from_user": "BOB", "text": "t",
             "date": "2026-01-01", "time": "10:00", "project": "ALPHA"}])
        jm.invalidate_cache()
        found = activity.get_mentions("NEW", path=self.mentions)
        self.assertEqual(len(found), 2)
        self.assertTrue(all(m["to_user"] == "NEW" for m in found))

    def test_activity_filter_by_new_returns_old_events(self):
        activity.log_event("OLD", "publish", "ALPHA", "a.ma", path=self.activity)
        activity.log_event("BOB", "publish", "ALPHA", "b.ma", path=self.activity)
        events = activity.get_all_events(user="NEW", path=self.activity)
        self.assertEqual([e["user"] for e in events], ["NEW"])
        shown, _ = activity.get_events_and_unread(user="NEW", path=self.activity)
        self.assertEqual([e["user"] for e in shown], ["NEW"])
        # the cached log objects were not mutated
        raw = get_repository().read_log("activity_log", str(self.activity))
        self.assertIn("OLD", [e.get("user") for e in raw])

    def test_calendar_compares_through_aliases(self):
        # A proposal made to OLD before the rename is answered by NEW, never by BOB.
        data = {"items": []}
        item = calendar.create_item(data, "BOB", "Rig", "OLD", "2026-10-05")
        self.assertEqual(item["status"], "proposed")
        with self.assertRaises(calendar.CalendarForbidden):
            calendar.respond_to_proposal(data, item["id"], "BOB", "accept")
        calendar.respond_to_proposal(data, item["id"], "New", "accept")
        self.assertEqual(item["status"], "accepted")

    def test_production_assignee_resolved_on_a_copy(self):
        doc = {"shots": [{"locked": {"by": "OLD"}, "step_details": {
            "anim": {"assignee": "OLD, BOB",
                     "comments": [{"author": "OLD"}], "retakes": [{"author": "OLD"}]}}}],
               "assets": []}
        out = resolve_production_doc(doc)
        detail = out["shots"][0]["step_details"]["anim"]
        self.assertEqual(detail["assignee"], "NEW, BOB")
        self.assertEqual(detail["comments"][0]["author"], "NEW")
        self.assertEqual(detail["retakes"][0]["author"], "NEW")
        self.assertEqual(out["shots"][0]["locked"]["by"], "NEW")
        self.assertEqual(doc["shots"][0]["step_details"]["anim"]["assignee"], "OLD, BOB")

    def test_calendar_items_resolved_on_a_copy(self):
        items = [{"owner": "OLD", "created_by": "BOB", "history": [{"by": "OLD"}]}, "not an item"]
        out = calendar.resolve_calendar_items(items)
        self.assertEqual(out[0]["owner"], "NEW")
        self.assertEqual(out[0]["history"][0]["by"], "NEW")
        self.assertEqual(out[1], "not an item")
        self.assertEqual(items[0]["owner"], "OLD")


if __name__ == "__main__":
    unittest.main()
