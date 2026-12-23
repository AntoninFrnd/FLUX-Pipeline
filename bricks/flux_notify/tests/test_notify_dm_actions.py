"""Buttons and menus under a bot DM (ADR 0091): Valider, Refuser, Donner a, Decaler; the retake events that carry them.

The desk and dispatcher run on fake ports; the production and calendar writes are the fakes' records.
"""

from __future__ import annotations

import copy
import os
from unittest import mock

from fake_ports import FakeAccounts, FakeBoard, FakeCalendar, FakeMentions, StoreCase, linked
from flux_notify.core import dm_buttons, settings
from flux_notify.core.events import make_event, production_changes
from flux_notify.infrastructure.machine_files import OutboxFile
from flux_notify.infrastructure.relay_http import SendResult
from flux_notify.services import dispatcher as dispatcher_module
from flux_notify.services.bot_desk import BotDesk
from flux_notify.services.discord_bot import BotContext, BotRegistry, BotRunner
from flux_notify.services.dispatcher import Dispatcher

T0 = 1_800_000_000.0


def shot_production() -> dict:
    return {
        "sequences": [{"id": "q_1", "name": "010"}],
        "shots": [
            {
                "id": "s_1",
                "seq_id": "q_1",
                "name": "0010",
                "step_details": {"anim": {"assignee": "LEA", "status": "WFA"}},
            }
        ],
        "assets": [],
    }


def task_event(kind="retake", key="anim") -> dict:
    return make_event(kind, "PROJ", "TOM", "010/0010", key, ["LEA"], ref={"id": "s_1", "task": key})


def proposal(item_id: str, status: str = "proposed", created_at: str = "1") -> dict:
    return {
        "id": item_id,
        "title": "Review",
        "owner": "LEA",
        "created_by": "TOM",
        "start": "2026-11-02",
        "end": "2026-11-03",
        "status": status,
        "created_at": created_at,
    }


class DeskCase(StoreCase):
    """A desk where LEA (Discord 111) is a lead, TOM and MAX are artists."""

    def setUp(self):
        super().setUp()
        self.people.users["MAX"] = {}
        self.board = FakeBoard(shot_production())
        self.calendar = FakeCalendar([proposal("cal_1")])
        self.mentions = FakeMentions()
        self.changes: list[tuple] = []
        self.desk = BotDesk(
            self.store,
            self.people,
            FakeAccounts(),
            self.mentions,
            self.calendar,
            self.board,
            lambda *args: self.changes.append(args),
        )

    def click(self, op, a="s_1", b="anim", clicked_in="PROJ", discord_id="111", values=None):
        """Click a button of a PROJ DM, from the DM of project *clicked_in*."""
        return self.desk.click(clicked_in, discord_id, dm_buttons.make_id(op, "PROJ", a, b), values)


class ComponentTests(DeskCase):
    def test_a_task_dm_has_valider_refuser_and_a_give_to_menu(self):
        rows = self.desk.components_for([task_event()], "LEA")
        buttons, menu = rows[0]["components"], rows[1]["components"][0]
        self.assertEqual([button["label"] for button in buttons], ["Valider", "Refuser"])
        self.assertEqual(dm_buttons.parse_id(buttons[0]["custom_id"]).op, "ok")  # type: ignore[union-attr]
        self.assertEqual(menu["placeholder"], "Donner a...")
        self.assertEqual([option["value"] for option in menu["options"]], ["LEA", "MAX", "TOM"])
        for component in (*buttons, menu):
            self.assertLessEqual(len(component["custom_id"]), dm_buttons.MAX_ID)

    def test_no_buttons_for_a_digest_a_mention_a_publish_or_a_task_without_ref(self):
        self.assertEqual(self.desk.components_for([task_event(), task_event()], "LEA"), [])
        for kind in ("mention", "publish"):
            self.assertEqual(self.desk.components_for([make_event(kind, "PROJ", "TOM", "x", "", ["LEA"])], "LEA"), [])
        self.assertEqual(self.desk.components_for([make_event("task", "PROJ", "TOM", "x", "anim", ["LEA"])], "LEA"), [])

    def test_a_task_key_too_long_for_a_custom_id_gets_no_buttons(self):
        self.assertEqual(self.desk.components_for([task_event(key="x" * 90)], "LEA"), [])

    def test_a_calendar_proposal_finds_its_newest_item_and_offers_the_postpone_menu(self):
        self.calendar.data = [proposal("cal_old", "accepted", "1"), proposal("cal_new", "proposed", "2")]
        event = make_event("calendar", "PROJ", "TOM", "2026-11-02 > 2026-11-03", "proposal", ["LEA"], text="Review")
        rows = self.desk.components_for([event], "LEA")
        self.assertEqual(dm_buttons.parse_id(rows[0]["components"][0]["custom_id"]).a, "cal_new")  # type: ignore[union-attr]
        self.assertEqual([option["value"] for option in rows[1]["components"][0]["options"]], ["1", "2", "7", "14"])

        answer = make_event("calendar", "PROJ", "LEA", "2026-11-02", "accept", ["TOM"], text="Review")
        self.assertEqual(self.desk.components_for([answer], "TOM"), [])


class ClickTests(DeskCase):
    def test_valider_and_refuser_write_the_existing_statuses_and_notify_the_hook(self):
        text, done = self.click("ok")
        self.assertTrue(done)
        self.assertIn("Valide par LEA", text)
        self.assertEqual(self.board.saved["shots"][0]["step_details"]["anim"]["status"], "APPROVED")

        self.click("no")
        self.assertEqual(self.board.saved["shots"][0]["step_details"]["anim"]["status"], "RTK")
        self.assertEqual(len(self.changes), 2)  # as a save in the app

    def test_give_to_changes_the_assignee_and_refuses_an_unknown_artist(self):
        _, done = self.click("give", values=["max"])
        self.assertTrue(done)
        self.assertEqual(self.board.saved["shots"][0]["step_details"]["anim"]["assignee"], "MAX")
        self.board.saved = None
        self.assertFalse(self.click("give", values=["NOBODY"])[1])
        self.assertIsNone(self.board.saved)

    def test_refused_clicks_write_nothing(self):
        self.assertEqual(
            self.click("ok", discord_id="999"), ("Ce compte Discord n'est pas lie a FLUX : tape /link.", False)
        )
        self.assertFalse(self.click("ok", clicked_in="OTHER")[1])
        self.assertFalse(self.click("ok", b="light")[1])
        self.assertFalse(self.click("ok", a="s_gone")[1])
        self.assertFalse(self.desk.click("PROJ", "111", "fx|rm|x|y|z")[1])
        self.assertIsNone(self.board.saved)
        self.assertEqual(self.changes, [])

    def test_postpone_moves_by_the_chosen_days_and_pings_the_author(self):
        text, done = self.click("post", a="cal_1", b="", values=["7"])
        self.assertTrue(done, text)
        self.assertEqual(self.calendar.answers[0][2:], ("postpone", "2026-11-09", "2026-11-10"))
        self.assertEqual(self.mentions.pings[0][2:], ("calendar", "postpone"))
        self.assertFalse(self.click("post", a="cal_1", b="", values=["3"])[1])  # not a menu duration

    def test_decline_answers_the_proposal(self):
        _, done = self.click("dec", a="cal_1", b="")
        self.assertTrue(done)
        self.assertEqual(self.calendar.answers[0][2], "decline")

    def test_a_calendar_answer_the_host_refuses_writes_and_pings_nothing(self):
        # The owner rule lives in the host's calendar: its PermissionError becomes a polite refusal, buttons kept.
        with mock.patch.object(self.calendar, "respond", side_effect=PermissionError("seul le destinataire")):
            text, done = self.click("acc", a="cal_1", b="")
        self.assertFalse(done)
        self.assertIn("FLUX a refuse", text)
        self.assertEqual(self.mentions.pings, [])


class RetakeEventTests(StoreCase):
    def test_a_retake_comment_is_an_event_with_its_ref_and_a_plain_note_is_not(self):
        before = shot_production()
        after = copy.deepcopy(before)
        after["shots"][0]["step_details"]["anim"]["comments"] = [{"id": "c_1", "kind": "retake", "text": "x"}]
        events = production_changes(before, after, project="PROJ", author="TOM")
        self.assertEqual(
            [(event["type"], event["recipients"], event["ref"]) for event in events],
            [("retake", ["LEA"], {"id": "s_1", "task": "anim"})],
        )
        self.assertEqual(events[0]["text"], "x")
        after["shots"][0]["step_details"]["anim"]["comments"].append({"id": "c_2", "text": "note"})
        self.assertEqual(production_changes(after, after, project="PROJ", author="TOM"), [])

    def test_a_parent_task_retake_reaches_the_subtask_artists(self):
        before = {
            "sequences": [],
            "assets": [
                {
                    "id": "a_1",
                    "type": "char",
                    "name": "hero",
                    "step_details": {"rig": {}, "rig|face": {"assignee": "MAX"}},
                }
            ],
            "shots": [],
        }
        after = copy.deepcopy(before)
        after["assets"][0]["step_details"]["rig"]["comments"] = [{"id": "c_1", "kind": "retake"}]
        events = production_changes(before, after, project="PROJ", author="TOM")
        self.assertEqual([(event["type"], event["recipients"]) for event in events], [("retake", ["MAX"])])


class SendWithButtonsTests(DeskCase):
    """The dispatcher builds the buttons with the desk and keeps them on both bot routes."""

    def setUp(self):
        super().setUp()
        self.people.users["LEA"] = linked("111")
        self.store.set_bot("PROJ", {"app_id": "9"}, "LEA")
        self.registry = BotRegistry()
        self.dispatcher = Dispatcher(
            self.store,
            OutboxFile(self.tmp / "queue.jsonl"),
            FakeAccounts(),
            self.registry,
            self.desk.components_for,
            lambda: "TOM",
        )
        patcher = mock.patch.dict(os.environ, {"FLUX_NOTIFY": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        dispatcher_module._webhook_cooldown.clear()
        self.dispatcher.enqueue(task_event("task"), now=T0, start_worker=False)

    def test_the_host_sends_the_buttons_with_the_dm(self):
        runner = BotRunner("PROJ", "TOK", BotContext(store=self.store, desk=self.desk, sent_ids=None))  # type: ignore[arg-type]
        runner.online = True
        self.registry.runners["PROJ"] = runner
        with mock.patch.object(dispatcher_module, "send_dm", return_value=SendResult(True, 200)) as send:
            self.assertEqual(self.dispatcher.flush(now=T0)["sent"], 1)
        components = send.call_args.args[3]
        self.assertEqual(components[0]["components"][0]["label"], "Valider")

    def test_the_shared_queue_keeps_the_buttons_for_the_host(self):
        self.store.write_alive("PROJ", "PC_A", T0)
        self.dispatcher.flush(now=T0 + 1)
        [item] = self.store.bot_queue_items("PROJ", T0 + 2)
        self.assertEqual(item["components"][0]["components"][1]["label"], "Refuser")

    def test_a_muted_type_is_never_queued(self):
        self.store.write_user("LEA", {"muted": ["publish"]})
        publish = make_event("publish", "PROJ", "TOM", "010/0010", "anim", ["LEA"])
        self.assertEqual(self.dispatcher.enqueue(publish, now=T0, start_worker=False), 0)
        self.assertTrue(settings.wants(self.store.read_user("LEA"), "task"))
