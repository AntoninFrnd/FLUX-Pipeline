"""SupervisorEntry with a fake identity store and a fake journal."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_roles.core.ports import any_non_empty_name, no_entry_refusal, no_legacy_supervisors, same_name
from flux_roles.services.project_roles import ProjectRoles
from flux_roles.services.supervisor_entry import SupervisorEntry


class _Identities:
    def __init__(self, identity):
        self.identity = identity
        self.entry = None

    def local_identity(self):
        return self.identity

    def set_local_identity(self, user):
        self.identity = user
        self.entry = None

    def current_entry(self):
        return self.entry

    def open_entry(self, project, user, by):
        self.entry = {"project": project, "user": user, "by": by}


class EntryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        (root / "PROJ").mkdir()
        self.roles = ProjectRoles(
            lambda project: root / project / "roles.json",
            lambda: "SUP",
            no_legacy_supervisors,
            same_name,
            no_entry_refusal,
            any_non_empty_name,
        )
        self.roles.init_project("PROJ", "SUP")
        self.identities = _Identities("SUP")
        self.lines = []
        self.fail_journal = False

    def entry(self, project="PROJ"):
        def write(path, line):
            if self.fail_journal:
                raise OSError("share down")
            self.lines.append((path.name, line))

        return SupervisorEntry(self.roles, self.identities, lambda: project, write)

    def test_supervisor_enters_and_leaves_with_journal(self):
        self.assertTrue(self.entry().enter_without_password("bob"))
        self.assertEqual(self.identities.entry, {"project": "PROJ", "user": "BOB", "by": "SUP"})
        self.assertTrue(self.entry().enter_without_password("SUP"))
        self.assertIsNone(self.identities.entry)
        self.assertEqual(
            [(name, line["action"]) for name, line in self.lines],
            [("sup_access.jsonl", "enter"), ("sup_access.jsonl", "leave")],
        )

    def test_artist_needs_the_password(self):
        self.identities.identity = "EVA"
        self.assertFalse(self.entry().enter_without_password("BOB"))
        self.assertFalse(self.entry().is_free_entry("BOB"))
        self.assertTrue(self.entry().is_free_entry("eva"))

    def test_no_active_project_no_free_entry(self):
        self.assertFalse(self.entry(project=None).identity_is_supervisor())

    def test_unwritable_journal_refuses_the_entry(self):
        self.fail_journal = True
        self.assertFalse(self.entry().enter_without_password("BOB"))
        self.assertIsNone(self.identities.entry)


if __name__ == "__main__":
    unittest.main()
