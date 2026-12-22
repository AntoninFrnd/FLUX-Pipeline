"""In-memory stand-ins for the host's ports, shared by the notify brick tests (no FLUX backend, no network)."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from flux_notify.infrastructure.standalone import FolderSetup
from flux_notify.services.settings_store import NotifyStore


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


class FakeVault:
    def __init__(self, tokens):
        self.tokens = tokens

    def load(self, project):
        return self.tokens.get(project, "")

    def projects(self):
        return sorted(self.tokens)


def linked(discord_id):
    """The notify prefs of an account linked by /link."""
    return {"notify": {"channel": "discord", "discord_id": discord_id, "discord_linked_at": "2026-12-01"}}


def production():
    """One shot (010/0010) with an anim task assigned to LEA."""
    return {
        "sequences": [{"id": "q", "name": "010"}],
        "shots": [{"id": "s1", "seq_id": "q", "name": "0010", "step_details": {"anim": {"assignee": "LEA"}}}],
        "assets": [],
    }


class StoreCase(unittest.TestCase):
    """A temp shared setup folder and a store over two people: LEA (linked to Discord 111) and TOM."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.people = FakePeople({"LEA": linked("111"), "TOM": {}})
        self.store = NotifyStore(FolderSetup(self.tmp), self.people)
