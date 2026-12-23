"""Pure rules of the project roles: ranks, actions, who may give which role."""

from __future__ import annotations

import unittest

from flux_roles.core import ranks
from flux_roles.core.errors import RoleError


def _roles(**members):
    return {"created_by": None, "members": dict(members), "members_only": False, "legacy": False}


class RankTests(unittest.TestCase):
    def test_actions_need_their_minimum_role(self):
        self.assertTrue(ranks.has_rank("artist", "edit_entity"))
        self.assertFalse(ranks.has_rank("junior", "edit_entity"))
        self.assertFalse(ranks.has_rank("lead", "delete_project"))
        self.assertFalse(ranks.has_rank(None, "edit_entity"))

    def test_unknown_action_is_an_error(self):
        with self.assertRaises(ValueError):
            ranks.has_rank("supervisor", "fly")

    def test_unlisted_artist_is_an_artist(self):
        self.assertEqual(ranks.role_in(_roles(), "EVA"), "artist")


class SetRoleRuleTests(unittest.TestCase):
    def test_lead_sets_up_to_lead_on_non_supervisors(self):
        roles = _roles(LEO="lead", SUP="supervisor")
        ranks.check_set_role(roles, "LEO", "EVA", "lead")
        with self.assertRaises(RoleError):
            ranks.check_set_role(roles, "LEO", "EVA", "supervisor")
        with self.assertRaises(RoleError):
            ranks.check_set_role(roles, "LEO", "SUP", "artist")

    def test_artist_sets_nothing(self):
        with self.assertRaises(RoleError):
            ranks.check_set_role(_roles(), "EVA", "BOB", "junior")

    def test_last_supervisor_is_never_demoted(self):
        with self.assertRaises(RoleError):
            ranks.check_set_role(_roles(SUP="supervisor"), "SUP", "SUP", "artist")
        ranks.check_set_role(_roles(SUP="supervisor", ANA="supervisor"), "SUP", "SUP", "artist")

    def test_unknown_role_and_no_actor(self):
        with self.assertRaises(ValueError):
            ranks.check_set_role(_roles(), "SUP", "EVA", "boss")
        with self.assertRaises(RoleError):
            ranks.check_set_role(_roles(), "", "EVA", "artist")


class NamesTests(unittest.TestCase):
    def test_clean_members_keeps_named_known_roles(self):
        raw = {" eva ": "lead", "": "artist", "BOB": "boss", "ANA": "junior"}
        self.assertEqual(ranks.clean_members(raw), {"EVA": "lead", "ANA": "junior"})
        self.assertEqual(ranks.clean_members(["x"]), {})

    def test_renamed_entry_loses_against_the_live_name(self):
        renames = {"OLD": "NEW"}
        members = {"OLD": "lead", "NEW": "junior", "ANA": "artist"}
        current = ranks.under_current_names(members, lambda name: renames.get(name, name))
        self.assertEqual(current, {"NEW": "junior", "ANA": "artist"})

    def test_member_rows_hide_options_without_a_user(self):
        rows = ranks.member_rows(_roles(SUP="supervisor"), ["eva"], "")
        self.assertEqual([row["assignable"] for row in rows], [[], []])

    def test_member_rows_never_offer_to_demote_the_last_supervisor(self):
        rows = {row["name"]: row for row in ranks.member_rows(_roles(SUP="supervisor"), ["EVA"], "SUP")}
        self.assertEqual(rows["SUP"]["assignable"], ["supervisor"])
        self.assertFalse(rows["SUP"]["removable"])
        self.assertTrue(rows["EVA"]["removable"])
        self.assertEqual(rows["EVA"]["assignable"], list(ranks.ROLES))


if __name__ == "__main__":
    unittest.main()
