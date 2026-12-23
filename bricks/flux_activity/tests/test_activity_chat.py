"""Team chat on plain files: per project, edits and deletes merged, mentions, journal and CLI."""

from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from flux_activity.core.chat import check_project_name, mention_targets, merge_chat
from flux_activity.core.ports import PlainNames
from flux_activity.infrastructure.file_store import FileStore
from flux_activity.infrastructure.folder_files import FolderFiles
from flux_activity.services.journal import Journal
from flux_activity.services.mentions import Mentions
from flux_activity.services.team_chat import TeamChat
from flux_activity.ui.cli import main


class RenamedNames(PlainNames):
    """OLD was renamed NEW."""

    def current(self, name: str) -> str:
        return "NEW" if name.upper() == "OLD" else name

    def same(self, first: object, second: object) -> bool:
        return super().same(self.current(str(first or "")), self.current(str(second or "")))

    def renamed(self) -> dict[str, str]:
        return {"OLD": "NEW"}


class ChatRulesTests(unittest.TestCase):
    def test_unsafe_project_names_are_refused(self) -> None:
        for bad in ("", None, "..", "../config", "ALPHA/sub", "C:x"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                check_project_name(bad)
        self.assertEqual(check_project_name(" ALPHA "), "ALPHA")

    def test_mentions_reach_known_users_once_never_the_author(self) -> None:
        users = ["ALICE", "BOB", "NEW"]
        targets = mention_targets("@alice @Alice @bob @ghost @old", "BOB", users, RenamedNames())
        self.assertEqual(targets, ["ALICE", "NEW"])

    def test_audience_limits_mentions(self) -> None:
        targets = mention_targets("@alice @bob", "CARL", ["ALICE", "BOB"], PlainNames(), lambda user: user == "BOB")
        self.assertEqual(targets, ["BOB"])

    def test_edits_and_deletes_merge_in_order(self) -> None:
        rows = [
            {"id": "m1", "message": "hello"},
            {"id": "m2", "message": "bye"},
            {"id": "x1", "op": "edit", "target": "m1", "message": "hello!", "date": "2026-12-14", "time": "10:00"},
            {"id": "x2", "op": "delete", "target": "m2"},
            {"id": "x3", "op": "edit", "target": "unknown", "message": "lost"},
        ]
        merged = merge_chat(rows)
        self.assertEqual([message["id"] for message in merged], ["m1"])
        self.assertEqual(merged[0]["message"], "hello!")
        self.assertEqual(merged[0]["edited"], "2026-12-14 10:00")


class TeamChatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.files = FolderFiles(self.root)
        for project in ("ALPHA", "BETA"):
            self.files.project_chat(project).parent.mkdir(parents=True)
        for user in ("ALICE", "BOB"):
            (self.root / "user_spec" / user).mkdir(parents=True)
        self.emitted: list[tuple[str, dict]] = []
        self.mentions = Mentions(FileStore(), self.files, PlainNames(), self.emit, self.files.users)
        self.chat = TeamChat(FileStore(), self.files, PlainNames(), self.mentions)

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def emit(self, kind: str, payload: dict) -> None:
        self.emitted.append((kind, payload))

    def test_messages_stay_in_their_project(self) -> None:
        self.assertIsNotNone(self.chat.post("BOB", "alpha only", "ALPHA"))
        self.assertIsNotNone(self.chat.post("BOB", "beta only", "BETA"))
        self.assertEqual([message["message"] for message in self.chat.messages(project="ALPHA")], ["alpha only"])
        with self.assertRaises(FileNotFoundError):
            self.chat.post("BOB", "lost", "GAMMA")

    def test_mention_is_stored_with_its_project_and_emitted(self) -> None:
        self.chat.post("BOB", "hey @alice", "BETA")

        mentions, unread = self.mentions.for_user_and_unread("ALICE")
        self.assertEqual((len(mentions), unread, mentions[0]["project"]), (1, 1, "BETA"))
        self.assertEqual(self.emitted[0][0], "mentions")

        self.assertTrue(self.mentions.mark_read("alice"))
        self.assertEqual(self.mentions.for_user_and_unread("ALICE")[1], 0)

    def test_only_the_author_edits_and_a_lead_deletes(self) -> None:
        message_id = self.chat.post("BOB", "first", "ALPHA")
        assert message_id is not None

        with self.assertRaises(PermissionError):
            self.chat.edit("ALICE", message_id, "hacked", "ALPHA")
        self.assertIsNone(self.chat.edit("BOB", message_id, "first", "ALPHA"))
        self.assertIsNotNone(self.chat.edit("BOB", message_id, "fixed", "ALPHA"))
        self.assertEqual(self.chat.messages(project="ALPHA")[0]["message"], "fixed")

        with self.assertRaises(PermissionError):
            self.chat.delete("ALICE", message_id, "ALPHA")
        self.chat.delete("ALICE", message_id, "ALPHA", is_lead=True)
        self.assertEqual(self.chat.messages(project="ALPHA"), [])
        with self.assertRaises(KeyError):
            self.chat.delete("BOB", message_id, "ALPHA")

    def test_call_rings_everyone_but_the_author_and_the_muted(self) -> None:
        (self.root / "user_spec" / "CARL").mkdir()
        self.chat.post("BOB", "call", "ALPHA", notify_all=True, quiet=lambda user: user == "CARL")
        self.assertEqual(self.emitted[-1][1]["targets"], ["ALICE"])


class JournalAndCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.emitted: list[str] = []

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_the_words_of_a_comment_are_kept_and_other_events_have_none(self) -> None:
        journal = Journal(FileStore(), FolderFiles(self.root), PlainNames(), lambda kind, _: None)
        journal.log_event("ADAM", "comment", "PROJ", "hero_geo", text="bras trop raide")
        journal.log_event("ADAM", "update", "PROJ", "hero_geo")
        texts = {entry["action"]: entry.get("text") for entry in journal.events()}
        self.assertEqual(texts, {"comment": "bras trop raide", "update": None})

    def test_publish_is_logged_portable_and_emitted(self) -> None:
        journal = Journal(FileStore(), FolderFiles(self.root), PlainNames(), lambda kind, _: self.emitted.append(kind))
        self.assertTrue(journal.log_publish("ADAM", "a_v001.ma", "PROJ", self.root / "PROJ" / "geo"))

        events, unread = journal.events_and_unread()
        self.assertEqual((len(events), unread), (1, 1))
        self.assertEqual(events[0]["dest_folder"], "$FLUX/PROJ/geo")
        self.assertEqual(self.emitted, ["publish_done"])

        self.assertTrue(journal.mark_read(events[0]["id"]))
        self.assertFalse(journal.mark_read("unknown"))
        self.assertEqual(journal.events_and_unread()[1], 0)

    def test_cli_logs_then_lists(self) -> None:
        self.assertEqual(main(["--root", str(self.root), "log", "ADAM", "publish", "PROJ", "--file", "a.ma"]), 0)

        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["--root", str(self.root), "events", "--project", "PROJ"]), 0)
        self.assertIn('"file": "a.ma"', output.getvalue())


if __name__ == "__main__":
    unittest.main()
