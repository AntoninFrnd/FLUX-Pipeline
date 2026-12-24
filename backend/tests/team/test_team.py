# test_team.py - chat TOOL widget (ADR 0077, 0091) through the team door: the flux_team records on the TOOL pages'
# journal with the page access rule and the project roles, chat messages with channel / thread / files, the /team
# routes. The record rules themselves are tested in bricks/flux_team/tests.

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

import core.json_manager as jm
from features.activity import api as cm
from features.team import api as team_api
from flux_flows.infrastructure.store import FlowStoreError
from routers import team as team_router

# Pin the JSON backend so a dev config flipped to sqlite does not fail these tests.
from tests.repository._backend import setUpModule, tearDownModule  # noqa: E402,F401


class TeamDoor(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="flux_team_"))
        for p in (mock.patch.object(team_api, "team_folder", lambda project: self.tmp / project / "team"),
                  mock.patch("core.paths.get_users_dir", lambda: self.tmp / "user_spec")):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _w(self, ops, user="ADAM", lead=False):
        return team_api.write_team("ALPHA", ops, user=user, is_lead=lead)

    def test_refusals_leave_as_store_errors(self) -> None:
        with self.assertRaises(FlowStoreError) as no:
            self._w([{"op": "put", "fields": {"kind": "channel", "name": "lighting"}}])
        self.assertEqual(no.exception.status, 403)
        # The TOOL pages' journal checks the field types of the team spec.
        with self.assertRaises(FlowStoreError):
            self._w([{"op": "put", "fields": {"kind": "channel", "name": "comp", "type": "stage"}}], lead=True)
        rid = self._w([{"op": "put", "fields": {"kind": "channel", "name": "comp"}}], lead=True)["rids"][0]
        self.assertEqual(team_api.read_team("ALPHA")["records"][0]["rid"], rid)

    def test_channel_access_who_sees_what(self) -> None:
        # 2026-10-30: a channel for some people / roles; leads see all. An old
        # `departments` list is dropped (ADR 0085): EVA no longer sees #rig through it.
        rig = json.dumps({"users": ["bob"], "departments": ["RIG"]})
        self._w([{"op": "put", "fields": {"kind": "channel", "name": "rig", "access": rig}},
                 {"op": "put", "fields": {"kind": "channel", "name": "leads", "access": json.dumps({"roles": ["lead"]})}},
                 {"op": "put", "fields": {"kind": "channel", "name": "open", "access": json.dumps({})}}], lead=True)
        for bad in ('{"roles": ["boss"]}', "not json", '{"users": ["a b"]}'):
            with self.assertRaises(FlowStoreError):
                self._w([{"op": "put", "fields": {"kind": "channel", "name": "x", "access": bad}}], lead=True)
        roles = {"created_by": None, "members": {"LEA": "lead", "SUP": "supervisor"}, "legacy": False}
        with mock.patch("features.roles.api.read_roles", return_value=roles):
            hidden = {u: team_api.hidden_channels("ALPHA", u) for u in ("BOB", "EVA", "CLEO", "LEA", "SUP")}
        self.assertEqual(hidden["BOB"], {"leads"})            # named in #rig
        self.assertEqual(hidden["EVA"], {"rig", "leads"})
        self.assertEqual(hidden["CLEO"], {"rig", "leads"})
        self.assertEqual((hidden["LEA"], hidden["SUP"]), (set(), set()))

    def test_mutes_in_the_users_folder(self) -> None:
        (self.tmp / "user_spec" / "BOB").mkdir(parents=True)
        recs = [{"rid": "c1", "kind": "channel", "name": "lighting", "group": "g1"}]
        team_api.write_mutes_of("BOB", "ALPHA", [], ["g1"])
        self.assertTrue(team_api.is_muted("BOB", "ALPHA", "lighting", recs))
        self.assertTrue((self.tmp / "user_spec" / "BOB" / "team_mutes.json").is_file())
        with mock.patch("core.paths.get_users_dir", side_effect=RuntimeError("no root")):
            self.assertEqual(team_api.read_mutes_of("BOB", "ALPHA"), {"channels": [], "groups": []})


class ChatFields(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "ALPHA").mkdir()
        self.mentions = self.tmp / "chatMentions.json"
        jm.invalidate_cache()
        self.notified = []
        for p in (mock.patch("core.paths.get_project_chat_path", lambda name: self.tmp / name / "teamChat.json"),
                  mock.patch("core.paths.get_mentions_path", lambda: self.mentions),
                  mock.patch.object(cm, "get_user_list", lambda: ["ADAM", "BOB", "CLEO"]),
                  mock.patch("features.notify.api.on_mentions", side_effect=lambda *a: self.notified.append(a))):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_channel_thread_files_and_call_notify(self) -> None:
        cm.send_message("ADAM", "hello", project="ALPHA")
        att = [{"name": "ref.png", "file": "0123456789abcdef0123.png", "size": 3, "image": True}]
        cm.send_message("BOB", "voir ref", project="ALPHA", channel="lighting", attachments=att)
        first = cm.get_messages(project="ALPHA")[0]["id"]
        cm.send_message("CLEO", "ok", project="ALPHA", channel="lighting", reply_to=first)
        cm.send_message("ADAM", "Reunion https://meet.jit.si/flux-alpha", project="ALPHA", notify_all=True)
        msgs = cm.get_messages(project="ALPHA")
        self.assertNotIn("channel", msgs[0])       # general: stored as before, the home chat reads the same file
        self.assertEqual((msgs[1]["channel"], msgs[1]["attachments"][0]["file"]), ("lighting", att[0]["file"]))
        self.assertEqual(msgs[2]["reply_to"], first)
        call = [n for n in self.notified if n[4] == "appel"]
        self.assertEqual(len(call), 1)
        self.assertEqual(sorted(call[0][1]), ["BOB", "CLEO"])

    def test_restricted_channel_mentions_only_its_audience(self) -> None:
        sees = {"ADAM", "BOB"}.__contains__
        cm.send_message("ADAM", "@BOB @CLEO regardez", project="ALPHA", channel="rig", audience=sees)
        cm.send_message("ADAM", "appel", project="ALPHA", channel="rig", notify_all=True, audience=sees)
        mention = [n for n in self.notified if n[2] == "ALPHA" and n[4] != "appel"]
        self.assertEqual(mention[0][1], ["BOB"])
        call = [n for n in self.notified if n[4] == "appel"]
        self.assertEqual(call[0][1], ["BOB"])

    def test_muted_artist_gets_no_call_but_still_mentions(self) -> None:
        # P5: a muted channel does not ring the phone for "Prevenir l'equipe"; @name still does.
        quiet = {"BOB"}.__contains__
        cm.send_message("ADAM", "@BOB appel", project="ALPHA", channel="rig", notify_all=True, quiet=quiet)
        call = [n for n in self.notified if n[4] == "appel"]
        self.assertEqual(call[0][1], ["CLEO"])
        mention = [n for n in self.notified if n[4] != "appel"]
        self.assertEqual(mention[0][1], ["BOB"])



class Routes(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="flux_team_routes_"))
        app = FastAPI()
        app.include_router(team_router.router, prefix="/team")
        self.client = TestClient(app)
        self.lead = False
        for p in (mock.patch.object(team_router, "_project_ok", lambda project: None),
                  mock.patch.object(team_api, "team_folder", lambda project: self.tmp / "team"),
                  mock.patch.object(team_api, "files_dir", lambda project: self.tmp / "team_files"),
                  mock.patch("core.config.get_current_user", return_value="ADAM"),
                  mock.patch("features.roles.api.can", side_effect=lambda *a, **k: self.lead)):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_meta_rights_and_files(self) -> None:
        r = self.client.post("/team/ALPHA/meta", json={"ops": [{"op": "put", "fields": {"kind": "channel", "name": "comp"}}]})
        self.assertEqual(r.status_code, 403)
        self.lead = True
        self.assertEqual(self.client.post("/team/ALPHA/meta", json={"ops": [{"op": "put", "fields": {"kind": "channel", "name": "comp"}}]}).status_code, 200)
        got = self.client.get("/team/ALPHA/meta").json()
        self.assertEqual((got["records"][0]["name"], got["lead"]), ("comp", True))
        src = self.tmp / "note.pdf"
        src.write_bytes(b"%PDF-1.4")
        att = self.client.post("/team/ALPHA/files", json={"path": str(src)}).json()
        self.assertEqual(self.client.get(f"/team/ALPHA/files/{att['file']}").content, b"%PDF-1.4")
        self.assertEqual(self.client.post("/team/ALPHA/files", json={"path": str(self.tmp / "x.bat")}).status_code, 422)

    def test_hidden_channel_left_out_of_chat_and_meta(self) -> None:
        from routers import activity as activity_router
        app = FastAPI()
        app.include_router(activity_router.router, prefix="/activity")
        client = TestClient(app)
        (self.tmp / "ALPHA").mkdir()
        (self.tmp / "user_spec").mkdir()
        jm.invalidate_cache()
        roles = {"created_by": None, "members": {}, "legacy": False}
        for p in (mock.patch("core.paths.get_project_chat_path", lambda name: self.tmp / name / "teamChat.json"),
                  mock.patch("core.paths.get_mentions_path", lambda: self.tmp / "chatMentions.json"),
                  mock.patch.object(cm, "get_user_list", lambda: ["ADAM", "BOB"]),
                  mock.patch.object(activity_router, "get_users_dir", lambda: self.tmp / "user_spec"),
                  mock.patch("features.roles.api.read_roles", return_value=roles),
                  mock.patch("features.notify.api.on_mentions")):
            p.start()
            self.addCleanup(p.stop)
        self.lead = True
        only_bob = json.dumps({"users": ["BOB"]})
        self.client.post("/team/ALPHA/meta", json={"ops": [{"op": "put", "fields": {"kind": "channel", "name": "secret", "access": only_bob}}]})
        self.assertEqual(client.post("/activity/chat", json={"project": "ALPHA", "message": "lead", "channel": "secret"}).status_code, 200)
        cm.send_message("BOB", "pour bob", project="ALPHA", channel="secret")
        cm.send_message("BOB", "tout le monde", project="ALPHA")
        self.assertEqual(len(client.get("/activity/chat", params={"project": "ALPHA"}).json()["messages"]), 3)
        self.lead = False                                   # ADAM, a plain artist, not in #secret
        got = client.get("/activity/chat", params={"project": "ALPHA"}).json()["messages"]
        self.assertEqual([m["message"] for m in got], ["tout le monde"])
        self.assertEqual(self.client.get("/team/ALPHA/meta").json()["records"], [])
        r = client.post("/activity/chat", json={"project": "ALPHA", "message": "hop", "channel": "secret"})
        self.assertEqual(r.status_code, 403)
        # Read only channel (P5): the artist reads, only leads post.
        self.lead = True
        self.client.post("/team/ALPHA/meta", json={"ops": [{"op": "put", "fields": {"kind": "channel", "name": "news", "read_only": True}}]})
        self.assertEqual(client.post("/activity/chat", json={"project": "ALPHA", "message": "info", "channel": "news"}).status_code, 200)
        self.lead = False
        r = client.post("/activity/chat", json={"project": "ALPHA", "message": "moi aussi", "channel": "news"})
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
