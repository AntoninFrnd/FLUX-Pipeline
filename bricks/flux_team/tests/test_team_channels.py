"""Team records through TeamChannels on the plain journal: lead rights, channel names, groups, reactions, access."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from flux_team import PlainJournal, Standing, TeamChannels, TeamError, is_read_only, shown_name


class JsonAccess:
    """{users, roles} JSON text; a role outside the four or a name with a space is refused, like the FLUX rule."""

    def _parse(self, text):
        raw = json.loads(text)
        if not isinstance(raw, dict):
            raise ValueError("acces invalide")
        if any(role not in ("junior", "artist", "lead", "supervisor") for role in raw.get("roles", [])):
            raise ValueError("role inconnu")
        if any(" " in user for user in raw.get("users", [])):
            raise ValueError("nom invalide")
        return [user.upper() for user in raw.get("users", [])], raw.get("roles", [])

    def restricts(self, text):
        users, roles = self._parse(text)
        return bool(users or roles)

    def admits(self, text, user, role):
        users, roles = self._parse(text)
        return user in users or role in roles


class Roles:
    def __init__(self, members):
        self.members = members

    def standing(self, project, user):
        role = self.members.get(user)
        return Standing(manages_channels=role in ("lead", "supervisor"), role=role)


class TeamChannelsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "team"
        self.team = self.team_with({})

    def team_with(self, members):
        return TeamChannels(
            folder=lambda project: self.folder, journal=PlainJournal(), access=JsonAccess(), rights=Roles(members)
        )

    def write(self, operations, user="ADAM", lead=False):
        return self.team.write("ALPHA", operations, user, lead)

    def records(self):
        return {record["rid"]: record for record in self.team.read("ALPHA")["records"]}

    def test_channels_are_for_leads(self):
        with self.assertRaises(TeamError) as refused:
            self.write([{"op": "put", "fields": {"kind": "channel", "name": "lighting"}}])
        self.assertEqual(refused.exception.status, 403)
        rid = self.write([{"op": "put", "fields": {"kind": "channel", "name": "lighting"}}], lead=True)["rids"][0]
        for bad in ({"kind": "channel", "name": "Lighting!"}, {"kind": "channel", "name": "lighting"}):
            with self.assertRaises(TeamError):
                self.write([{"op": "put", "fields": bad}], lead=True)
        for link in ("http://meet.google.com/x", "javascript:alert(1)", "https://a b"):
            with self.assertRaises(TeamError):
                self.write([{"op": "put", "rid": rid, "fields": {"call_link": link}}], lead=True)
        self.write([{"op": "put", "rid": rid, "fields": {"archived": True}}], lead=True)
        self.assertEqual(self.records()[rid]["archived"], True)

    def test_recreated_channel_starts_empty(self):
        old = self.write([{"op": "put", "fields": {"kind": "channel", "name": "lighting"}}], lead=True)["rids"][0]
        self.write([{"op": "put", "rid": old, "fields": {"archived": True}}], lead=True)
        new_channel = {"kind": "channel", "name": "lighting-2", "title": "lighting"}
        new = self.write([{"op": "put", "fields": new_channel}], lead=True)["rids"][0]
        with self.assertRaises(TeamError) as busy:
            self.write([{"op": "put", "rid": old, "fields": {"archived": None}}], lead=True)
        self.assertEqual(busy.exception.status, 409)
        with self.assertRaises(TeamError):
            third = {"kind": "channel", "name": "lighting-3", "title": "lighting"}
            self.write([{"op": "put", "fields": third}], lead=True)
        self.write([{"op": "put", "rid": new, "fields": {"archived": True}}], lead=True)
        self.write([{"op": "put", "rid": old, "fields": {"archived": None}}], lead=True)
        self.assertEqual(shown_name(self.records()[new]), "lighting")

    def test_general_stays_open_text(self):
        general = self.write([{"op": "put", "fields": {"kind": "channel", "name": "general"}}], lead=True)["rids"][0]
        for bad in ({"title": "accueil"}, {"read_only": True}, {"type": "voice"}, {"access": '{"roles": ["lead"]}'}):
            with self.assertRaises(TeamError):
                self.write([{"op": "put", "rid": general, "fields": bad}], lead=True)

    def test_groups_voice_and_options(self):
        group = self.write([{"op": "put", "fields": {"kind": "group", "name": "Prod"}}], lead=True)["rids"][0]
        for bad in (
            {"kind": "group", "name": "  "},
            {"kind": "group", "name": "x" * 41},
            {"kind": "group", "name": "prod"},
        ):
            with self.assertRaises(TeamError):
                self.write([{"op": "put", "fields": bad}], lead=True)
        voice = {"kind": "channel", "name": "daily", "type": "voice", "group": group}
        channel = self.write([{"op": "put", "fields": voice}], lead=True)["rids"][0]
        bad_values = (
            {"group": "nope"},
            {"group": channel},
            {"user_limit": 100},
            {"user_limit": True},
            {"voice_status": "x" * 121},
        )
        for bad in bad_values:
            with self.assertRaises(TeamError):
                self.write([{"op": "put", "rid": channel, "fields": bad}], lead=True)
        self.write([{"op": "put", "rid": channel, "fields": {"user_limit": 5, "read_only": True}}], lead=True)
        self.assertTrue(is_read_only(self.records()[channel]))
        self.assertTrue(is_read_only({"type": "announcement"}))
        self.assertFalse(is_read_only(None))

    def test_reactions_by_author_pins_by_leads(self):
        reaction = {"kind": "reaction", "target": "m1", "emoji": "like"}
        bob = self.write([{"op": "put", "fields": reaction}], user="BOB")["rids"][0]
        with self.assertRaises(TeamError) as other:
            self.write([{"op": "del", "rid": bob}], user="ADAM")
        self.assertEqual(other.exception.status, 403)
        self.write([{"op": "del", "rid": bob}], user="BOB")
        with self.assertRaises(TeamError):
            self.write([{"op": "put", "fields": {"kind": "pin", "target": "m1"}}])
        with self.assertRaises(TeamError):
            self.write([{"op": "put", "fields": {"kind": "reaction", "emoji": "like"}}])
        self.write([{"op": "put", "fields": {"kind": "pin", "target": "m1"}}], lead=True)
        self.assertEqual([record["kind"] for record in self.records().values()], ["pin"])

    def test_who_sees_what(self):
        self.write(
            [
                {"op": "put", "fields": {"kind": "channel", "name": "rig", "access": '{"users": ["bob"]}'}},
                {"op": "put", "fields": {"kind": "channel", "name": "leads", "access": '{"roles": ["lead"]}'}},
                {"op": "put", "fields": {"kind": "channel", "name": "open", "access": "{}"}},
            ],
            lead=True,
        )
        for bad in ('{"roles": ["boss"]}', "not json", '{"users": ["a b"]}'):
            with self.assertRaises(TeamError):
                self.write([{"op": "put", "fields": {"kind": "channel", "name": "x", "access": bad}}], lead=True)
        team = self.team_with({"LEA": "lead", "SUP": "supervisor"})
        hidden = {user: team.hidden_channels("ALPHA", user) for user in ("BOB", "EVA", "LEA", "SUP")}
        self.assertEqual(hidden, {"BOB": {"leads"}, "EVA": {"rig", "leads"}, "LEA": set(), "SUP": set()})

    def test_group_access_inherited_until_archived(self):
        prod = {"kind": "group", "name": "Prod", "access": '{"roles": ["lead"]}'}
        group = self.write([{"op": "put", "fields": prod}], lead=True)["rids"][0]
        self.write(
            [
                {"op": "put", "fields": {"kind": "channel", "name": "synced", "group": group}},
                {
                    "op": "put",
                    "fields": {"kind": "channel", "name": "own", "group": group, "access": '{"users": ["EVA"]}'},
                },
                {"op": "put", "fields": {"kind": "channel", "name": "open", "group": group, "access": "{}"}},
            ],
            lead=True,
        )
        self.assertEqual(self.team.hidden_channels("ALPHA", "EVA"), {"synced"})
        self.assertEqual(self.team.hidden_channels("ALPHA", "BOB"), {"synced", "own"})
        self.write([{"op": "put", "rid": group, "fields": {"archived": True}}], lead=True)
        self.assertEqual(self.team.hidden_channels("ALPHA", "BOB"), {"own"})

    def test_hidden_channels_without_root_is_empty(self):
        def no_root(project):
            raise RuntimeError("no root")

        team = TeamChannels(folder=no_root, journal=PlainJournal(), access=JsonAccess(), rights=Roles({}))
        self.assertEqual(team.hidden_channels("ALPHA", "BOB"), set())


if __name__ == "__main__":
    unittest.main()
