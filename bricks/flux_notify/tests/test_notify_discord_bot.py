"""The Discord bot (ADR 0073): /link codes and account mapping, slash command answers, DM REST calls, the shared queue
pump, the bot token on disk and the env switches. No real Discord: a local FakeRelay or patched sends.
"""

from __future__ import annotations

import json
import os
import sys
import time
import unittest
from unittest import mock

from fake_ports import FakeAccounts, FakeBoard, FakeCalendar, FakeMentions, FakeVault, StoreCase, production
from fake_relay import FakeRelay
from flux_notify.core import bot_texts, settings
from flux_notify.infrastructure.bot_process import ProcessLock
from flux_notify.infrastructure.machine_files import OutboxFile, SentIds
from flux_notify.infrastructure.relay_http import SendResult
from flux_notify.infrastructure.token_vault import TokenVault
from flux_notify.services import discord_bot
from flux_notify.services.bot_desk import BotDesk
from flux_notify.services.bot_host import BotHost
from flux_notify.services.discord_bot import BotContext, BotRegistry, BotRunner
from flux_notify.services.dispatcher import Dispatcher

NOW = 1_800_000_000.0
TODAY = time.mktime((2026, 10, 30, 12, 0, 0, 0, 0, -1))


class LinkCase(StoreCase):
    """Nobody linked yet, and a desk to answer slash commands."""

    def setUp(self):
        super().setUp()
        self.people.users = {"LEA": {}, "TOM": {}}
        self.calendar = FakeCalendar([])
        self.desk = BotDesk(
            self.store, self.people, FakeAccounts(), FakeMentions(), self.calendar, FakeBoard(production()), mock.Mock()
        )

    def link(self, name="LEA", discord_id="111"):
        self.store.add_link_code("P", "ABCD2345", discord_id, NOW)
        self.store.link_discord("P", name, "ABCD2345", NOW)


class LinkTests(LinkCase):
    def test_code_is_stored_hashed_links_once_and_is_dropped_when_used(self):
        self.store.add_link_code("P", "ABCD2345", "111", NOW)
        raw = (self.tmp / "discord_links.json").read_text(encoding="utf-8")
        self.assertNotIn("ABCD2345", raw)

        prefs = self.store.link_discord("P", "LEA", "abcd2345", NOW + 1)  # typed in lower case
        self.assertEqual(prefs["discord_id"], "111")
        self.assertEqual(self.store.user_for_discord("111"), "LEA")

        self.store.drop_link_codes("P", {"111"}, NOW + 2)  # the host removes a used code
        with self.assertRaises(ValueError):
            self.store.link_discord("P", "TOM", "ABCD2345", NOW + 3)

    def test_discord_name_is_kept_by_the_code_and_unlink_clears_it(self):
        self.store.add_link_code("P", "ABCD2345", "111", NOW, "lea_d")
        prefs = self.store.link_discord("P", "LEA", "ABCD2345", NOW)
        self.assertEqual(self.store.read_user("LEA")["discord_name"], "lea_d")
        self.assertTrue(settings.is_linked(prefs))

        prefs = self.store.write_user("LEA", {"discord_id": ""})
        self.assertFalse(settings.is_linked(prefs))
        self.assertEqual(prefs["discord_name"], "")

    def test_a_typed_id_is_never_trusted_after_a_link(self):
        self.link()
        prefs = self.store.write_user("LEA", {"discord_id": "222"})
        self.assertFalse(settings.is_linked(prefs))
        self.assertIsNone(self.store.user_for_discord("222"))

    def test_the_bot_counts_as_a_channel_only_for_a_linked_account(self):
        project = {**settings.PROJECT_DEFAULTS, "discord_bot": {"app_id": "9"}}
        typed = {"channel": "discord", "discord_id": "111", "discord_linked_at": ""}
        self.assertFalse(settings.has_channel(typed, project))
        self.assertTrue(settings.has_channel({**typed, "discord_linked_at": "x"}, project))


class CommandTests(LinkCase):
    def test_link_command_gives_a_code_that_links_and_stores_the_discord_name(self):
        text = self.desk.answer("P", "link", "111", NOW, "lea_d")
        code = text.split("**")[1]
        self.assertEqual(len(code), 8)

        stored = json.loads((self.tmp / "discord_links.json").read_text(encoding="utf-8"))
        self.assertEqual([entry["discord_name"] for entry in stored["codes"].values()], ["lea_d"])
        self.store.link_discord("P", "LEA", code, NOW)
        self.assertEqual(self.store.user_for_discord("111"), "LEA")

    def test_commands_are_registered(self):
        # /chat was removed by ADR 0091.
        self.assertEqual({command["name"] for command in bot_texts.COMMANDS}, {"link", "mentions", "calendar"})

    def test_calendar_refused_when_not_linked_or_only_typed_by_hand(self):
        self.assertEqual(self.desk.answer("P", "calendar", "999", NOW), bot_texts.NOT_LINKED)
        self.store.write_user("TOM", {"discord_id": "222"})
        self.assertEqual(self.desk.answer("P", "calendar", "222", NOW), bot_texts.NOT_LINKED)

    def test_calendar_answers_for_the_linked_owner_only(self):
        self.link()
        self.calendar.data = [
            {
                "id": "a",
                "title": "Rig Lea",
                "owner": "LEA",
                "created_by": "TOM",
                "start": "2026-11-02",
                "end": "2026-11-05",
                "status": "proposed",
            },
            {
                "id": "b",
                "title": "Pas a moi",
                "owner": "TOM",
                "created_by": "LEA",
                "start": "2026-10-30",
                "end": "2026-10-30",
                "status": "proposed",
            },
        ]
        text = self.desk.answer("P", "calendar", "111", TODAY)
        self.assertIn("2026-11-02 > 2026-11-05 **Rig Lea** (de TOM)", text)
        self.assertNotIn("Pas a moi", text)


class TextTests(unittest.TestCase):
    """The answers are pure functions of the rows they get."""

    def test_mentions_of_this_project_only_on_one_line(self):
        rows = [
            {"project": "P", "from_user": "TOM", "text": "@lea check\nça", "date": "2026-10-30", "time": "10:00"},
            {"project": "OTHER", "from_user": "TOM", "text": "pas ici", "date": "2026-10-30", "time": "09:00"},
        ]
        text = bot_texts.mentions_reply("P", rows)
        self.assertIn("**TOM** : @lea check ça", text)
        self.assertNotIn("pas ici", text)

    def test_calendar_shows_proposals_then_open_items_and_hides_the_rest(self):
        def item(title, status, start, end="", by="TOM"):
            return {"title": title, "status": status, "start": start, "end": end or start, "created_by": by}

        rows = [
            item("Rig Lea", "proposed", "2026-11-02", "2026-11-05"),
            item("Skin", "accepted", "2026-10-20", "2026-10-25"),
            item("Anim", "in_progress", "2026-10-30"),
            item("Fini", "done", "2026-10-01"),
            item("Refuse", "declined", "2026-10-01"),
        ]
        text = bot_texts.calendar_reply("P", rows, "2026-10-30")
        self.assertIn("1 proposition(s) a valider", text)
        self.assertIn("**Skin** (pas commence, en retard)", text)
        self.assertIn("2026-10-30 **Anim** (en cours)", text)
        for hidden in ("Fini", "Refuse"):
            self.assertNotIn(hidden, text)

    def test_calendar_empty_and_too_long_cut_between_whole_lines(self):
        self.assertIn("Rien pour toi", bot_texts.calendar_reply("P", [], "2026-10-30"))
        many = [
            {"title": "t" * 200, "status": "proposed", "start": "2026-11-01", "end": "2026-11-01", "created_by": "TOM"}
            for _ in range(30)
        ]
        text = bot_texts.calendar_reply("P", many, "2026-10-30")
        self.assertLessEqual(len(text), bot_texts.MAX_CHARS)
        self.assertTrue(text.endswith("- (suite dans FLUX)"))
        self.assertTrue(all(line.endswith(")") for line in text.splitlines()[1:]))

    def test_invite_url_asks_no_permission(self):
        url = bot_texts.invite_url("9")  # ADR 0091: DMs, slash commands and buttons need none
        self.assertTrue(url.endswith("permissions=0"))
        self.assertIn("client_id=9", url)

    def test_the_result_line_fits_discord_limit(self):
        text = bot_texts.with_result("x" * 3000, "Valide par LEA")
        self.assertLessEqual(len(text), bot_texts.MAX_CHARS)
        self.assertTrue(text.endswith("> Valide par LEA"))


class RestTests(unittest.TestCase):
    def setUp(self):
        self.relay = FakeRelay()
        self.addCleanup(self.relay.close)
        self.relay.status, self.relay.body = 200, b'{"id": "c1"}'
        patcher = mock.patch.object(discord_bot, "API", self.relay.url)
        patcher.start()
        self.addCleanup(patcher.stop)
        discord_bot._dm_channels.clear()

    def test_dm_opens_the_channel_then_posts_without_pings(self):
        self.assertTrue(discord_bot.send_dm("TOK", "111", "hello").ok)
        self.assertEqual([r["path"] for r in self.relay.requests], ["/users/@me/channels", "/channels/c1/messages"])
        self.assertEqual(self.relay.requests[1]["json"]["allowed_mentions"], {"parse": []})

    def test_the_payload_carries_the_components(self):
        rows = [{"type": 1, "components": [{"type": 2, "style": 3, "label": "Valider", "custom_id": "fx|ok|k|a|b"}]}]
        self.assertTrue(discord_bot.send_dm("TOK", "111", "hello", rows).ok)
        self.assertEqual(self.relay.requests[1]["json"]["components"], rows)

    def test_a_bad_discord_id_is_permanent_and_nothing_is_sent(self):
        self.assertTrue(discord_bot.send_dm("TOK", "not-an-id", "x").permanent)
        self.assertEqual(self.relay.requests, [])


class BotChannelTests(StoreCase):
    """Dispatcher._via_bot: which way a DM leaves (host here, shared queue, webhook, wait)."""

    def setUp(self):
        super().setUp()
        self.registry = BotRegistry()
        self.dispatcher = Dispatcher(
            self.store,
            OutboxFile(self.tmp / "queue.jsonl"),
            FakeAccounts(),
            self.registry,
            lambda e, w: [],
            lambda: "TOM",
        )
        self.project = {**settings.PROJECT_DEFAULTS, "discord_bot": {"app_id": "9"}, "discord_webhook": ""}
        self.prefs = {"channel": "discord", "discord_id": "111", "discord_linked_at": "x"}

    def host_here(self) -> None:
        runner = BotRunner("P", "TOK", BotContext(store=self.store, desk=None, sent_ids=None))  # type: ignore[arg-type]
        runner.online = True
        self.registry.runners["P"] = runner

    def test_the_host_sends_the_dm_itself(self):
        self.host_here()
        with mock.patch("flux_notify.services.dispatcher.send_dm", return_value=SendResult(True, 200)) as send:
            result = self.dispatcher._via_bot("P", self.project, self.prefs, "hello", NOW)
        self.assertTrue(result and result.ok)
        send.assert_called_once_with("TOK", "111", "hello", None)

    def test_offline_bot_waits_without_a_webhook_and_falls_back_with_one(self):
        waiting = self.dispatcher._via_bot("P", self.project, self.prefs, "hello", NOW)
        fallback = self.dispatcher._via_bot(
            "P", {**self.project, "discord_webhook": "https://x"}, self.prefs, "hi", NOW
        )
        self.assertEqual((waiting.ok, waiting.permanent), (False, False))  # type: ignore[union-attr]
        self.assertIsNone(fallback)

    def test_not_linked_or_no_bot_uses_the_webhook_path(self):
        self.assertIsNone(
            self.dispatcher._via_bot("P", self.project, {**self.prefs, "discord_linked_at": ""}, "x", NOW)
        )
        self.assertIsNone(self.dispatcher._via_bot("P", settings.PROJECT_DEFAULTS, self.prefs, "x", NOW))

    def test_pump_sends_each_queued_dm_once(self):
        self.store.bot_queue_add("P", "TOM", {"id": "a1", "discord_id": "111", "text": "t", "created": NOW}, NOW)
        sent = SentIds(self.tmp / "sent.json", keep_s=1000.0)
        with mock.patch.object(discord_bot, "send_dm", return_value=SendResult(True, 200)) as send:
            self.assertEqual(discord_bot.pump(self.store, "P", "TOK", sent, NOW + 1), 1)
            self.assertEqual(discord_bot.pump(self.store, "P", "TOK", sent, NOW + 2), 0)
        send.assert_called_once()


class BotSwitchTests(StoreCase):
    def host(self, tokens: dict[str, str]) -> BotHost:
        context = BotContext(store=self.store, desk=None, sent_ids=None)  # type: ignore[arg-type]
        return BotHost(BotRegistry(), FakeVault(tokens), context, ProcessLock(self.tmp / "bot.lock", "app"))

    def test_disabled_by_env(self):
        self.store.set_bot("P", {"app_id": "9"}, "LEA")
        with mock.patch.dict(os.environ, {"FLUX_NOTIFY": "1", "FLUX_DISCORD_BOT": "0"}):
            self.assertFalse(self.host({"P": "tok"}).start("P"))

    def test_no_token_on_this_pc_means_no_bot(self):
        self.store.set_bot("P", {"app_id": "9"}, "LEA")
        with mock.patch.dict(os.environ, {"FLUX_NOTIFY": "1", "FLUX_DISCORD_BOT": "1"}):
            self.assertFalse(self.host({}).start("P"))


@unittest.skipUnless(sys.platform == "win32", "DPAPI is Windows only")
class TokenVaultTests(StoreCase):
    def test_token_is_encrypted_on_disk_and_round_trips(self):
        vault = TokenVault(self.tmp / "tokens.json")
        vault.save("P", "MTIz.secret-token")
        self.assertNotIn("secret-token", (self.tmp / "tokens.json").read_text(encoding="utf-8"))
        self.assertEqual(vault.load("P"), "MTIz.secret-token")
        self.assertEqual(vault.projects(), ["P"])
        vault.delete("P")
        self.assertEqual(vault.load("P"), "")


if __name__ == "__main__":
    unittest.main()
