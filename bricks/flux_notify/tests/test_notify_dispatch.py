"""Dispatcher rules the first brick tests leave out: errors never reach the caller, 24 h expiry, retry after a relay
outage, one digest text per person, secrets out of logs. Sends are patched; nothing leaves this machine.
"""

from __future__ import annotations

import logging
import os
from unittest import mock

from fake_ports import FakeAccounts, StoreCase
from fake_relay import dead_url
from flux_notify.core import queue_rules
from flux_notify.core.events import make_event
from flux_notify.infrastructure import relay_http
from flux_notify.infrastructure.machine_files import OutboxFile
from flux_notify.infrastructure.relay_http import SendResult
from flux_notify.services import dispatcher as dispatcher_module
from flux_notify.services.discord_bot import BotRegistry
from flux_notify.services.dispatcher import Dispatcher

T0 = 1_800_000_000.0
SECRET_HOOK = "https://discord.com/api/webhooks/1/SECRETabcd"


class DispatchCase(StoreCase):
    def setUp(self):
        super().setUp()
        self.people.users["LEA"]["notify"]["channel"] = "discord"
        self.outbox = OutboxFile(self.tmp / "queue.jsonl")
        self.dispatcher = Dispatcher(
            self.store, self.outbox, FakeAccounts(), BotRegistry(), lambda e, w: [], lambda: "TOM"
        )
        self.store.write_project("PROJ", {"discord_webhook": SECRET_HOOK}, "LEA")
        patcher = mock.patch.dict(os.environ, {"FLUX_NOTIFY": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        dispatcher_module._webhook_cooldown.clear()

    def enqueue(self, kind="mention", author="ADAM", at=T0) -> int:
        event = make_event(kind, "PROJ", author, "SQ010/SH010", "ANIM", ["LEA"], at=at)
        return self.dispatcher.enqueue(event, now=at, start_worker=False)


class QueueTests(DispatchCase):
    def test_a_queue_write_error_never_raises_into_the_caller(self):
        with mock.patch.object(self.outbox, "add", side_effect=OSError("disk full")):
            self.assertEqual(self.enqueue(), 0)

    def test_an_item_expires_after_24_hours(self):
        self.enqueue()
        with mock.patch.object(dispatcher_module, "send_webhook", return_value=SendResult(False, 0)):
            self.dispatcher.flush(now=T0)
            self.assertEqual(self.dispatcher.flush(now=T0 + queue_rules.MAX_AGE_S + 1)["expired"], 1)
        self.assertEqual(self.outbox.load(), [])

    def test_a_relay_outage_keeps_the_item_then_the_retry_sends_it(self):
        self.enqueue()
        with mock.patch.object(dispatcher_module, "send_webhook", return_value=SendResult(False, 0)):
            self.assertEqual(self.dispatcher.flush(now=T0)["retry"], 1)
        item = self.outbox.load()[0]
        self.assertEqual(item["attempts"], 1)
        self.assertGreater(item["next_try"], T0)

        with mock.patch.object(dispatcher_module, "send_webhook", return_value=SendResult(True, 204)):
            self.assertEqual(self.dispatcher.flush(now=T0 + 1)["waiting"], 1)  # backoff not over
            self.assertEqual(self.dispatcher.flush(now=item["next_try"])["sent"], 1)
        self.assertEqual(self.outbox.load(), [])


class MessageTests(DispatchCase):
    def test_two_publishes_of_one_person_make_one_counted_message(self):
        self.enqueue("publish")
        self.enqueue("publish", author="TOM")
        with mock.patch.object(dispatcher_module, "send_webhook", return_value=SendResult(True, 204)) as send:
            stats = self.dispatcher.flush(now=T0 + 301)
        self.assertEqual(stats["sent"], 2)
        send.assert_called_once()
        text, pinged = send.call_args.args[1], send.call_args.args[2]
        self.assertTrue(text.startswith("2 notifications FLUX"))
        self.assertEqual(pinged, ["111"])

    def test_a_digest_waits_for_its_delay(self):
        self.enqueue("publish")
        with mock.patch.object(dispatcher_module, "send_webhook") as send:
            self.assertEqual(self.dispatcher.flush(now=T0 + 10)["waiting"], 1)
        send.assert_not_called()

    def test_secrets_never_reach_the_logs(self):
        self.enqueue()
        down = f"{dead_url()}/api/webhooks/1/SECRETabcd"

        def send_to_a_dead_relay(_hook, text, user_ids=()):
            return relay_http.send_webhook(down, text, user_ids)

        with (
            mock.patch.object(dispatcher_module, "send_webhook", side_effect=send_to_a_dead_relay),
            self.assertLogs("flux", level=logging.DEBUG) as logs,
        ):
            self.dispatcher.flush(now=T0)
        text = "\n".join(logs.output)
        self.assertNotIn("SECRETabcd", text)
        self.assertNotIn(down, text)
