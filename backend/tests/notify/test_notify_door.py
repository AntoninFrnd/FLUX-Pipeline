# test_notify_door.py - the notify door (features/notify/api.py) over the flux_notify brick: its hooks, FLUX's side
# of the ports, the headless bot entry and the /notify routes. The engine rules (queue, grouping, retries, bot,
# DM buttons, lock) are the brick's tests (bricks/flux_notify/tests). No real network, no real APPDATA.

from __future__ import annotations

import dataclasses
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from features.notify import api as notify_api

BACKEND = Path(__file__).resolve().parents[2]
WEBHOOK = "https://discord.com/api/webhooks/1/SECRETabcd"


class _Recorder:
    def __init__(self):
        self.events = []

    def enqueue(self, event):
        self.events.append(event)
        return 1


class _Door(unittest.TestCase):
    """A temp project and a temp %APPDATA%/FluxPipeline; background work runs at once."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.users = {}
        patches = [
            mock.patch("core.paths.get_project_path", return_value=self.tmp / "PROJ"),
            mock.patch.object(notify_api, "machine_files", return_value=notify_api.MachineFiles(self.tmp / "pc")),
            mock.patch.object(notify_api, "in_background", side_effect=lambda work, name: work()),
            mock.patch("utils.user_utils.list_users", side_effect=lambda: list(self.users)),
            mock.patch("utils.user_utils.read_user_data", side_effect=lambda n: dict(self.users.get(n, {}))),
            mock.patch("utils.user_utils.write_user_data", side_effect=lambda n, d: self.users.update({n: d}) or True),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)


class HookTests(_Door):
    def with_recorder(self):
        recorder = _Recorder()
        kit = SimpleNamespace(dispatcher=recorder, publish_feed=notify_api._FLUX, people=notify_api._FLUX)
        patch = mock.patch.object(notify_api, "kit", return_value=kit)
        patch.start()
        self.addCleanup(patch.stop)
        return recorder

    def test_mentions_without_targets_or_project_queue_nothing(self):
        recorder = self.with_recorder()
        notify_api.on_mentions("ADAM", [], "PROJ")
        notify_api.on_mentions("ADAM", ["LEA"], None)
        self.assertEqual(recorder.events, [])

    def test_chat_mention_is_one_event_on_the_chat(self):
        recorder = self.with_recorder()
        notify_api.on_mentions("ADAM", ["LEA"], "PROJ", text="@lea hello")
        [event] = recorder.events
        self.assertEqual((event["type"], event["entity"], event["recipients"]), ("mention", "chat", ["LEA"]))
        self.assertEqual(event["text"], "@lea hello")

    def test_production_save_queues_each_change(self):
        recorder = self.with_recorder()
        changes = [{"type": "task"}, {"type": "retake"}]
        with mock.patch.object(notify_api, "production_events", return_value=changes) as events:
            notify_api.on_production("PROJ", {"a": 1}, {"a": 2}, "ADAM")
        events.assert_called_once_with("PROJ", {"a": 1}, {"a": 2}, "ADAM")
        self.assertEqual(recorder.events, changes)

    def test_publish_goes_to_followers_with_a_channel_only(self):
        recorder = self.with_recorder()
        self.users = {
            "LEA": {"notify": {"channel": "discord"}, "production": {"favorites": ["PROJ|010/0010|*"]}},
            "TOM": {"notify": {"channel": "discord"}, "production": {"favorites": []}},
            "MAX": {"notify": {"channel": "none"}, "production": {"favorites": ["PROJ|010/0010|*"]}},
        }
        parsed = {"is_shot": True, "seq": "010", "shot": "0010", "step": "anim", "task": "main"}
        with mock.patch("features.production.api.load_production", return_value={}), \
             mock.patch("features.production.api.parse_publish_event", return_value=parsed), \
             mock.patch("features.activity.api.reason_for",
                        side_effect=lambda ev, **kw: "followed_shot" if kw["favorites"] else None):
            notify_api.on_publish("ADAM", "proj_sq010_sh0010_anim_main_default_v001.usd", "PROJ")
        [event] = recorder.events
        self.assertEqual(event["recipients"], ["LEA"])
        self.assertEqual((event["entity"], event["detail"]), ("010/0010", "anim"))

    def test_nobody_to_tell_queues_nothing(self):
        recorder = self.with_recorder()
        with mock.patch("features.production.api.parse_publish_event", return_value=None):
            notify_api.on_publish("ADAM", "notes.txt", "PROJ")
        self.assertEqual(recorder.events, [])


class MentionHookTests(unittest.TestCase):
    """features.activity hands every chat @mention and calendar ping to the door."""

    def _record(self, *args, **kwargs):
        from features.activity import api as activity_api
        with mock.patch.object(activity_api, "get_user_list", return_value=["LEA", "ADAM"]), \
             mock.patch.object(activity_api, "load_aliases", return_value={}), \
             mock.patch.object(activity_api.Feeds, "append", return_value=True), \
             mock.patch("core.paths.get_mentions_path", return_value=Path("unused.json")), \
             mock.patch.object(notify_api, "on_mentions") as on_mentions:
            activity_api.record_mentions(*args, **kwargs)
        return on_mentions

    def test_chat_mentions_carry_the_message(self):
        on_mentions = self._record("ADAM", "m1", "@lea secret plan @adam", "2026-10-30", "10:00", "PROJ")
        on_mentions.assert_called_once_with("ADAM", ["LEA"], "PROJ", "mention", "", "", "@lea secret plan @adam")

    def test_calendar_ping_carries_the_title_not_the_ping_text(self):
        on_mentions = self._record("ADAM", "c1", "@lea te propose : Review (2026-11-02)", "2026-10-30", "10:00",
                                   "PROJ", notify_kind="calendar", notify_detail="proposal",
                                   notify_entity="2026-11-02", notify_text="Review")
        on_mentions.assert_called_once_with("ADAM", ["LEA"], "PROJ", "calendar", "proposal", "2026-11-02", "Review")


class PortTests(_Door):
    def test_settings_live_in_the_project_setup_folder_and_queue_on_this_pc(self):
        store = notify_api.kit().store
        store.write_project("PROJ", {"discord_webhook": WEBHOOK}, "ADAM")
        self.assertTrue((self.tmp / "PROJ" / "_flux_setup" / "collab.json").is_file())
        self.users = {"LEA": {"notify": {"channel": "discord", "discord_id": "111"}}}
        with mock.patch.dict(os.environ, {"FLUX_NOTIFY": "1"}), \
             mock.patch("features.accounts.api.load_aliases", return_value={}):
            queued = notify_api.kit().dispatcher.enqueue(
                notify_api.mention_event("ADAM", ["LEA"], "PROJ"), start_worker=False)
        self.assertEqual(queued, 1)
        self.assertEqual([item["recipient"] for item in notify_api.load_outbox()], ["LEA"])
        self.assertTrue((self.tmp / "pc" / "notify_queue.jsonl").is_file())

    def test_old_ntfy_channel_reads_as_none_and_is_refused(self):
        # ADR 0091: ntfy is gone; an account that chose it receives nothing until it links Discord.
        self.users = {"LEA": {"notify": {"channel": "ntfy", "ntfy_topic": "flux_old"}}}
        store = notify_api.kit().store
        self.assertEqual(store.read_user("LEA")["channel"], "none")
        self.assertNotIn("ntfy_topic", store.read_user("LEA"))
        with self.assertRaises(ValueError):
            store.write_user("LEA", {"channel": "ntfy"})

    def test_calendar_answer_saves_then_pings_back(self):
        data = {"items": [{"id": "c1"}]}
        with mock.patch("features.calendar.api.load_calendar", return_value=data), \
             mock.patch("features.calendar.api.respond_to_proposal", return_value={"id": "c1"}) as respond, \
             mock.patch("features.calendar.api.save_calendar") as save, \
             mock.patch("features.activity.api.record_mentions") as record:
            self.assertEqual(notify_api._FLUX.respond("PROJ", "c1", "LEA", "accept", None, None), {"id": "c1"})
            notify_api._FLUX.ping("LEA", "@ADAM a accepte", "PROJ", kind="calendar", detail="accept",
                                  entity="2026-11-02", title="Review")
        respond.assert_called_once_with(data, "c1", "LEA", "accept", None, None)
        save.assert_called_once_with("PROJ", data)
        kwargs = record.call_args.kwargs
        self.assertEqual((kwargs["notify_kind"], kwargs["notify_text"], kwargs["project"]), ("calendar", "Review", "PROJ"))

    def test_only_leads_and_supervisors_validate(self):
        from features.roles import api as roles_api
        self.assertTrue(notify_api._FLUX.can_validate(roles_api.LEAD))
        self.assertTrue(notify_api._FLUX.can_validate(roles_api.SUPERVISOR))
        self.assertFalse(notify_api._FLUX.can_validate("artist"))


class HeadlessTests(_Door):
    def test_dev_command_runs_main_with_the_flag(self):
        exe, args, cwd = notify_api._headless_command()
        self.assertEqual(args, [str(BACKEND / "main.py"), notify_api.HEADLESS_FLAG])
        self.assertEqual(Path(cwd), BACKEND)
        self.assertTrue(Path(exe).is_file())

    def test_cli_runs_headless_then_frees_the_lock(self):
        self.addCleanup(setattr, notify_api.PROCESS, "mode", notify_api.PROCESS.mode)
        with mock.patch.dict(os.environ, {"FLUX_NOTIFY": "1", "FLUX_DISCORD_BOT": "1"}), \
             mock.patch("core.config.get", return_value=""):
            self.assertEqual(notify_api.run_discord_bot_cli(), 0)  # no token on this PC: exits at once
        self.assertEqual(notify_api.PROCESS.mode, "headless")
        self.assertFalse((self.tmp / "pc" / "discord_bot.lock").exists())

    def test_main_flag_exits_without_starting_the_server(self):
        env = {**os.environ, "FLUX_NOTIFY": "0", "FLUX_PORT": "1"}
        out = subprocess.run([sys.executable, str(BACKEND / "main.py"), notify_api.HEADLESS_FLAG], cwd=str(BACKEND),
                             env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        self.assertNotIn("Uvicorn running", out.stderr + out.stdout)


class _RouterDoor(_Door):
    """The /notify routes on a test client, as user LEA, with a webhook on PROJ."""

    def setUp(self):
        super().setUp()
        from routers import notify as notify_router
        app = FastAPI()
        app.include_router(notify_router.router, prefix="/notify")
        self.client = TestClient(app)
        patches = [
            mock.patch("utils.project_utils.project_exists", return_value=True),
            mock.patch("core.config.get_current_user", return_value="LEA"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        notify_api.kit().store.write_project("PROJ", {"discord_webhook": WEBHOOK}, "ADAM")


class RouterTests(_RouterDoor):
    def test_webhook_edit_needs_a_lead(self):
        from features.roles import api as roles_api
        with mock.patch.object(roles_api, "require", side_effect=roles_api.RoleError("lead requis")):
            res = self.client.put("/notify/project/PROJ", json={"discord_webhook": "https://discord.com/x"})
        self.assertEqual(res.status_code, 403)
        self.assertEqual(notify_api.kit().store.read_project("PROJ")["discord_webhook"], WEBHOOK)

    def test_project_answer_masks_the_webhook(self):
        self.users = {"LEA": {}}
        with mock.patch("features.roles.api.can", return_value=False):
            res = self.client.get("/notify/project/PROJ")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("SECRETabcd", res.text)
        self.assertEqual(res.json()["without_channel"], ["LEA"])
        self.assertEqual(res.json()["bot"], {"configured": False})

    def test_me_and_status(self):
        self.users = {"LEA": {"notify": {"channel": "discord", "discord_id": "111"}}}
        me = self.client.get("/notify/me", params={"project": "PROJ"}).json()
        self.assertTrue(me["project_has_webhook"])
        self.assertFalse(me["discord_linked"])  # typed by hand, never proven by /link
        self.assertEqual(self.client.get("/notify/status").json()["queued"], 0)

    def test_background_refused_without_a_token_here(self):
        res = self.client.put("/notify/project/PROJ/bot/background", json={"enabled": True})
        self.assertEqual(res.status_code, 400)


class _MemoryVault:
    """The bot tokens of this PC, in memory (the real vault is Windows DPAPI)."""

    def __init__(self):
        self.tokens: dict[str, str] = {}

    def save(self, project, token):
        self.tokens[project] = token

    def load(self, project):
        return self.tokens.get(project, "")

    def delete(self, project):
        self.tokens.pop(project, None)

    def projects(self):
        return sorted(self.tokens)


class BotRoutesTests(_RouterDoor):
    """PUT / DELETE /notify/project/{p}/bot with a bot already registered by another PC (ADR 0082)."""

    def setUp(self):
        super().setUp()
        self.vault = _MemoryVault()
        real = notify_api.kit()
        real.store.set_bot("PROJ", {"app_id": "9", "name": "FLUXBOT", "host": "PC_A (adam)"}, "ADAM")
        self.host = mock.Mock()  # no bot thread is started
        kit = dataclasses.replace(real, vault=self.vault, host=self.host)
        patches = [
            mock.patch.object(notify_api, "kit", return_value=kit),
            mock.patch.object(notify_api, "host_name", return_value="PC_B (lea)"),
            mock.patch("features.roles.api.require"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.store = kit.store

    def put_token(self, app_id: str):
        with mock.patch.object(notify_api, "check_token", return_value={"app_id": app_id, "name": "BOT"}):
            return self.client.put("/notify/project/PROJ/bot", json={"token": "x"})

    def test_token_of_another_bot_is_refused(self):
        res = self.put_token("7")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(self.vault.tokens, {})

    def test_second_pc_becomes_a_candidate_and_the_registered_bot_is_kept(self):
        res = self.put_token("9")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.vault.tokens, {"PROJ": "x"})
        self.assertEqual(self.store.read_project("PROJ")["discord_bot"]["host"], "PC_A (adam)")
        bot = res.json()["bot"]
        self.assertTrue(bot["hosted_here"])
        self.assertEqual(bot["this_pc"], "PC_B (lea)")
        self.host.start.assert_called_once_with("PROJ")

    def test_remove_this_pc_only_keeps_the_bot_for_the_others(self):
        self.vault.tokens["PROJ"] = "x"
        self.store.write_candidate("PROJ", "PC_B (lea)", time.time())
        res = self.client.delete("/notify/project/PROJ/bot", params={"this_pc_only": True})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.vault.tokens, {})
        self.assertEqual(self.store.bot_candidates("PROJ", time.time()), [])
        self.assertTrue(res.json()["bot"]["configured"])


if __name__ == "__main__":
    unittest.main()
