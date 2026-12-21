"""Settings store, dispatcher, bot desk, bot host and CLI on fake ports (no FLUX backend, no network)."""

from __future__ import annotations

import copy
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from flux_notify.core import dm_buttons, settings
from flux_notify.core.events import make_event
from flux_notify.infrastructure.bot_process import ProcessLock
from flux_notify.infrastructure.machine_files import MachineFiles, OutboxFile
from flux_notify.infrastructure.relay_http import SendResult
from flux_notify.infrastructure.standalone import FolderSetup
from flux_notify.services import dispatcher as dispatcher_module
from flux_notify.services.bot_desk import BotDesk
from flux_notify.services.bot_host import BotHost
from flux_notify.services.discord_bot import BotContext, BotRegistry
from flux_notify.services.dispatcher import Dispatcher
from flux_notify.services.settings_store import NotifyStore
from flux_notify.ui import cli


class FakePeople:
    def __init__(self, users=None):
        self.users = users or {}

    def names(self):
        return sorted(self.users)

    def read(self, name):
        return copy.deepcopy(self.users.get(name, {}))

    def write(self, name, data):
        self.users[name] = data
        return True


class FakeAccounts:
    def __init__(self, aliases=None):
        self.table = aliases or {}

    def aliases(self):
        return dict(self.table)

    def resolve(self, name, aliases):
        return aliases.get(name.upper(), name.upper()) or None

    def same(self, first, second, aliases=None):
        table = self.table if aliases is None else aliases
        return table.get(first.upper(), first.upper()) == table.get(second.upper(), second.upper())


class FakeCalendar:
    def __init__(self, items):
        self.data = items
        self.answers = []

    def items(self, project):
        return copy.deepcopy(self.data)

    def resolved(self, project):
        return copy.deepcopy(self.data)

    def respond(self, project, item_id, user, action, start, end):
        self.answers.append((item_id, user, action, start, end))
        item = dict(next(i for i in self.data if i["id"] == item_id))
        if start:
            item["start"], item["end"] = start, end
        return item


class FakeBoard:
    def __init__(self, production, role="lead"):
        self.production = production
        self.my_role = role
        self.saved = None

    def role(self, project, user):
        return self.my_role

    def can_validate(self, role):
        return role in ("lead", "supervisor")

    def load(self, project):
        return copy.deepcopy(self.production)

    def update(self, entity, key, patch):
        entity["step_details"][key].update(patch)

    def save(self, project, production):
        self.saved = production
        return True


class FakeMentions:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.pings = []

    def unread(self, user):
        return list(self.rows)

    def ping(self, author, text, project, *, kind, detail, entity, title):
        self.pings.append((author, text, kind, detail))


def _linked(discord_id):
    return {"notify": {"channel": "discord", "discord_id": discord_id, "discord_linked_at": "2026-12-01"}}


class StoreCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.people = FakePeople({"LEA": _linked("111"), "TOM": {}})
        self.store = NotifyStore(FolderSetup(self.tmp), self.people)


class StoreTests(StoreCase):
    def test_project_settings_round_trip_and_masked_webhook_kept(self):
        url = "https://discord.com/api/webhooks/1/abcdWXYZ"
        self.store.write_project("P", {"discord_webhook": url, "digest_minutes": 500}, "LEA")
        self.store.write_project("P", {"discord_webhook": settings.mask(url)}, "LEA")
        stored = self.store.read_project("P")
        self.assertEqual((stored["discord_webhook"], stored["digest_minutes"]), (url, settings.DIGEST_MAX))
        self.assertEqual(settings.public_project(stored)["discord_webhook"], "****WXYZ")

    def test_webhook_must_be_https(self):
        with self.assertRaises(ValueError):
            self.store.write_project("P", {"discord_webhook": "http://x"}, "LEA")

    def test_hand_typed_id_is_not_linked_and_link_code_proves_it(self):
        prefs = self.store.write_user("TOM", {"channel": "discord", "discord_id": "222"})
        self.assertFalse(settings.is_linked(prefs))
        self.assertTrue(self.store.add_link_code("P", "abcd2345", "222", 100.0, "tom#1"))
        prefs = self.store.link_discord("P", "TOM", "ABCD2345", 200.0)
        self.assertTrue(settings.is_linked(prefs))
        self.assertEqual(self.store.user_for_discord("222"), "TOM")

    def test_link_code_expires_and_one_discord_account_per_person(self):
        self.store.add_link_code("P", "CODE", "222", 0.0)
        with self.assertRaises(ValueError):
            self.store.link_discord("P", "TOM", "CODE", 10_000.0)
        self.store.add_link_code("P", "CODE2", "111", 0.0)
        with self.assertRaises(ValueError):
            self.store.link_discord("P", "TOM", "CODE2", 1.0)

    def test_muted_types_are_cleaned(self):
        prefs = self.store.write_user("TOM", {"muted": ["publish", "mention"]})
        self.assertEqual(prefs["muted"], ["mention", "publish"])
        with self.assertRaises(ValueError):
            self.store.write_user("TOM", {"muted": ["spam"]})

    def test_bot_presence_candidates_and_shared_queue(self):
        self.store.write_alive("P", "PC_A", 1000.0)
        self.assertEqual(self.store.bot_host_now("P", 1050.0), "PC_A")
        self.assertFalse(self.store.bot_alive("P", 2000.0))
        self.store.write_candidate("P", "PC_B", 1000.0)
        self.assertEqual(self.store.bot_candidates("P", 1100.0), ["PC_B"])
        self.store.drop_candidate("P", "PC_B")
        self.assertEqual(self.store.bot_candidates("P", 1100.0), [])
        self.store.bot_queue_add("P", "tom", {"id": "x1", "discord_id": "111", "text": "t", "created": 1000.0}, 1000.0)
        self.assertEqual([i["id"] for i in self.store.bot_queue_items("P", 1001.0)], ["x1"])


class DispatcherTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.outbox = OutboxFile(self.tmp / "queue.jsonl")
        self.bots = BotRegistry()
        self.dispatcher = Dispatcher(
            self.store, self.outbox, FakeAccounts({"OLDLEA": "LEA"}), self.bots, lambda e, w: [], lambda: "TOM"
        )
        self.store.write_project("P", {"discord_webhook": "https://hook"}, "LEA")
        patcher = mock.patch.dict(os.environ, {"FLUX_NOTIFY": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        dispatcher_module._webhook_cooldown.clear()

    def test_enqueue_resolves_aliases_drops_author_and_muted(self):
        self.store.write_user("TOM", {"channel": "discord", "discord_id": "222", "muted": ["mention"]})
        event = make_event("mention", "P", "ADAM", "chat", "", ["oldlea", "ADAM", "TOM"])
        self.assertEqual(self.dispatcher.enqueue(event, now=1000.0, start_worker=False), 1)
        self.assertEqual([i["recipient"] for i in self.outbox.load()], ["LEA"])

    def test_publish_waits_for_the_digest_delay(self):
        event = make_event("publish", "P", "ADAM", "SQ/SH", "ANIM", ["LEA"])
        self.dispatcher.enqueue(event, now=1000.0, start_worker=False)
        self.assertEqual(self.outbox.load()[0]["due"], 1000.0 + 5 * 60)

    def test_disabled_queues_nothing(self):
        with mock.patch.dict(os.environ, {"FLUX_NOTIFY": "0"}):
            self.assertEqual(self.dispatcher.enqueue(make_event("mention", "P", "A", recipients=["LEA"])), 0)

    def test_flush_groups_per_person_on_the_webhook(self):
        for text in ("a", "b"):
            event = make_event("mention", "P", "ADAM", "chat", "", ["LEA"], at=1000.0, text=text)
            self.dispatcher.enqueue(event, now=1000.0, start_worker=False)
        with mock.patch.object(dispatcher_module, "send_webhook", return_value=SendResult(True, 204)) as send:
            stats = self.dispatcher.flush(now=1001.0)
        self.assertEqual(stats["sent"], 2)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(self.outbox.load(), [])

    def test_failed_send_backs_off_and_permanent_drops(self):
        self.dispatcher.enqueue(make_event("mention", "P", "ADAM", recipients=["LEA"]), now=1000.0, start_worker=False)
        with mock.patch.object(dispatcher_module, "send_webhook", return_value=SendResult(False, 500)):
            self.assertEqual(self.dispatcher.flush(now=1001.0)["retry"], 1)
        self.assertEqual(self.outbox.load()[0]["attempts"], 1)
        with mock.patch.object(dispatcher_module, "send_webhook", return_value=SendResult(False, 404, permanent=True)):
            self.assertEqual(self.dispatcher.flush(now=5000.0)["dropped"], 1)
        self.assertEqual(self.outbox.load(), [])

    def test_bot_online_elsewhere_leaves_the_dm_in_the_shared_queue(self):
        self.store.set_bot("P", {"app_id": "9", "name": "BOT"}, "LEA")
        self.store.write_alive("P", "PC_A", 1000.0)
        self.dispatcher.enqueue(make_event("task", "P", "ADAM", recipients=["LEA"]), now=1000.0, start_worker=False)
        self.assertEqual(self.dispatcher.flush(now=1001.0)["sent"], 1)
        queued = self.store.bot_queue_items("P", 1002.0)
        self.assertEqual(queued[0]["discord_id"], "111")
        self.assertTrue((self.tmp / "notify_bot" / "TOM.json").is_file())

    def test_no_channel_is_dropped(self):
        self.dispatcher.enqueue(make_event("mention", "P", "ADAM", recipients=["TOM"]), now=1.0, start_worker=False)
        self.assertEqual(self.dispatcher.flush(now=2.0)["no_channel"], 1)


def _production():
    return {
        "sequences": [{"id": "q", "name": "010"}],
        "shots": [{"id": "s1", "seq_id": "q", "name": "0010", "step_details": {"anim": {"assignee": "LEA"}}}],
        "assets": [],
    }


class DeskTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.board = FakeBoard(_production())
        self.calendar = FakeCalendar(
            [
                {
                    "id": "c1",
                    "status": "proposed",
                    "owner": "LEA",
                    "created_by": "TOM",
                    "start": "2026-12-01",
                    "end": "2026-12-01",
                    "title": "Review",
                }
            ]
        )
        self.mentions = FakeMentions([{"project": "P", "from_user": "TOM", "text": "hey", "date": "d", "time": "t"}])
        self.changes = []
        self.desk = BotDesk(
            self.store,
            self.people,
            FakeAccounts(),
            self.mentions,
            self.calendar,
            self.board,
            lambda *args: self.changes.append(args),
        )

    def test_task_buttons_and_approve_click(self):
        event = make_event("task", "P", "TOM", "010/0010", "anim", ["LEA"], ref={"id": "s1", "task": "anim"})
        rows = self.desk.components_for([event], "LEA")
        ok_id = rows[0]["components"][0]["custom_id"]
        answer, done = self.desk.click("P", "111", ok_id)
        self.assertTrue(done, answer)
        self.assertEqual(self.board.saved["shots"][0]["step_details"]["anim"]["status"], "APPROVED")
        self.assertEqual(len(self.changes), 1)

    def test_artist_cannot_approve_and_other_project_is_refused(self):
        self.board.my_role = "artist"
        custom_id = dm_buttons.make_id("ok", "P", "s1", "anim")
        self.assertFalse(self.desk.click("P", "111", custom_id)[1])
        self.assertEqual(self.desk.click("OTHER", "111", custom_id)[0], "Ce bouton appartient a un autre projet.")
        self.assertFalse(self.desk.click("P", "999", custom_id)[1])

    def test_calendar_postpone_pings_the_author(self):
        event = make_event("calendar", "P", "TOM", "2026-12-01", "proposal", ["LEA"], text="Review")
        rows = self.desk.components_for([event], "LEA")
        self.assertEqual(len(rows), 2)
        answer, done = self.desk.click("P", "111", dm_buttons.make_id("post", "P", "c1"), ["7"])
        self.assertTrue(done, answer)
        self.assertEqual(self.calendar.answers[0][2:], ("postpone", "2026-12-08", "2026-12-08"))
        self.assertEqual(self.mentions.pings[0][2:], ("calendar", "postpone"))
        self.assertFalse(self.desk.click("P", "111", dm_buttons.make_id("post", "P", "c1"), ["3"])[1])

    def test_slash_commands(self):
        self.assertIn("Ton code", self.desk.answer("P", "link", "333", 1.0))
        self.assertEqual(
            self.desk.answer("P", "mentions", "999", 1.0), "Ce compte Discord n'est pas lie a FLUX : tape /link."
        )
        self.assertIn("**TOM** : hey", self.desk.answer("P", "mentions", "111", 1.0))
        self.assertIn("proposition(s) a valider", self.desk.answer("P", "calendar", "111", 1.0))


class FakeVault:
    def __init__(self, tokens):
        self.tokens = tokens

    def load(self, project):
        return self.tokens.get(project, "")

    def projects(self):
        return sorted(self.tokens)


class BotHostTests(StoreCase):
    def test_start_needs_token_bot_and_local_lock(self):
        self.store.set_bot("P", {"app_id": "9"}, "LEA")
        registry = BotRegistry()
        context = BotContext(store=self.store, desk=None, sent_ids=None)
        lock = ProcessLock(self.tmp / "bot.lock", "app")
        host = BotHost(registry, FakeVault({"P": "tok", "Q": ""}), context, lock, enabled=lambda: True)
        with mock.patch("flux_notify.services.bot_host.BotRunner.start") as start:
            self.assertEqual(host.start_all(), ["P"])  # Q has no token on this PC
        start.assert_called_once()
        self.assertIsNotNone(lock.holder())
        host.stop("P")
        self.assertIsNone(lock.holder())


class CliTests(unittest.TestCase):
    def test_settings_and_empty_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with redirect_stdout(out):
                code = cli.main(["--setup", tmp, "--machine", tmp, "settings"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.getvalue())["digest_minutes"], 5)
            out = io.StringIO()
            with redirect_stdout(out):
                cli.main(["--machine", tmp, "queue"])
            self.assertEqual(json.loads(out.getvalue()), [])
            self.assertEqual(MachineFiles(Path(tmp)).queue.name, "notify_queue.jsonl")


if __name__ == "__main__":
    unittest.main()
