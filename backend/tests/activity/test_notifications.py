# Retake 04: personal notifications (Self / Global) per artist and per project.

from __future__ import annotations

import unittest

from features.activity.api import (
    assignments, followed_shots, personal_feed, reason_for,
)

PROJECT = "PROJ"

PRODUCTION = {
    "sequences": [{"id": "s1", "name": "010"}],
    "shots": [
        {"id": "a", "seq_id": "s1", "name": "0010",
         "steps": [{"name": "anim", "step_tokens": ["anim"]}],
         "step_details": {"anim": {"assignee": "bob"}}},
        {"id": "b", "seq_id": "s1", "name": "0020",
         "steps": [{"name": "lighting", "step_tokens": ["light"]}],
         "step_details": {"lighting|main": {"assignee": "ALICE"}}},
    ],
    "assets": [{"id": "c", "type": "char", "name": "utah", "steps": [{"name": "geo", "step_tokens": []}]}],
}

SHOT10_ANIM = "proj_sq010_sh0010_anim_main_default_v002.ma"
SHOT20_LIGHT = "proj_sq010_sh0020_light_main_default_v001.usd"
UTAH_GEO = "proj_char_utah_geo_main_default_v003.usd"


def _ev(file: str, user: str = "CARL", project: str = PROJECT, time: str = "10:00:00", action: str = "publish") -> dict:
    return {"id": f"{file}{time}{project}", "user": user, "action": action, "file": file,
            "project": project, "date": "2026-10-08", "time": time}


EVENTS = [
    _ev(SHOT10_ANIM, time="10:05:00"),
    _ev(SHOT20_LIGHT, time="10:04:00"),
    _ev(UTAH_GEO, time="10:03:00"),
    _ev(SHOT10_ANIM, project="OTHER", time="10:02:00"),
]

ALICE_FAVS = [f"{PROJECT}|010/0010|*", f"{PROJECT}|099/0999|*"]
BOB_FAVS = [f"{PROJECT}|char/utah|geo", "OTHER|010/0010|*"]


class Notifications(unittest.TestCase):
    def _feed(self, user: str, favs: list[str], scope: str = "self") -> list[dict]:
        return personal_feed(EVENTS, project=PROJECT, scope=scope, favorites=favs,
                             assigned=assignments(PRODUCTION, user))

    def test_assignments_by_row_name_and_step_tokens(self) -> None:
        self.assertEqual(assignments(PRODUCTION, "Bob"), {("010/0010", "anim")})
        self.assertEqual(assignments(PRODUCTION, "alice"),
                         {("010/0020", "lighting"), ("010/0020", "light")})
        self.assertEqual(assignments(PRODUCTION, ""), set())

    def test_two_artists_see_their_own_events_only(self) -> None:
        alice = {(e["file"], e["reason"]) for e in self._feed("ALICE", ALICE_FAVS)}
        bob = {(e["file"], e["reason"]) for e in self._feed("BOB", BOB_FAVS)}
        self.assertEqual(alice, {(SHOT10_ANIM, "followed_shot"), (SHOT20_LIGHT, "assigned")})
        self.assertEqual(bob, {(SHOT10_ANIM, "assigned"), (UTAH_GEO, "favorite")})

    def test_favorite_with_task_matches_that_task_only(self) -> None:
        self.assertEqual(reason_for(EVENTS[2], project=PROJECT, favorites=[f"{PROJECT}|char/utah|geo|main"],
                                    assigned=set()), "favorite")
        self.assertIsNone(reason_for(EVENTS[2], project=PROJECT, favorites=[f"{PROJECT}|char/utah|geo|sculpt"],
                                     assigned=set()))

    def test_camel_case_favorite_matches(self) -> None:
        # D61: favorite keys keep the token case ("oldTree" is not "oldtree").
        event = _ev("proj_char_oldTree_geo_main_default_v001.usd")
        self.assertEqual(reason_for(event, project=PROJECT, favorites=[f"{PROJECT}|char/oldTree|geo"],
                                    assigned=set()), "favorite")
        self.assertIsNone(reason_for(event, project=PROJECT, favorites=[f"{PROJECT}|char/oldtree|geo"],
                                     assigned=set()))

    def test_other_project_never_leaks(self) -> None:
        # Bob follows shot 0010 of OTHER: not an event of PROJ, and OTHER events are never returned.
        for scope in ("self", "global"):
            self.assertTrue(all(e["project"] == PROJECT for e in self._feed("BOB", BOB_FAVS, scope)))
        self.assertIsNone(reason_for(EVENTS[3], project=PROJECT, favorites=BOB_FAVS, assigned=set()))

    def test_global_keeps_every_project_event_with_reason(self) -> None:
        feed = self._feed("ALICE", ALICE_FAVS, "global")
        self.assertEqual(len(feed), 3)
        self.assertEqual([e["reason"] for e in feed], ["followed_shot", "assigned", None])

    def test_empty_states(self) -> None:
        self.assertEqual(self._feed("NOBODY", []), [])
        self.assertEqual(followed_shots([], PROJECT), [])

    def test_followed_shots_of_project_only_and_unique(self) -> None:
        favs = ALICE_FAVS + [ALICE_FAVS[0], f"{PROJECT}|char/utah|geo"]
        self.assertEqual(followed_shots(favs, PROJECT), [("010", "0010"), ("099", "0999")])
        self.assertEqual(followed_shots(favs, "OTHER"), [])

    def test_duplicate_lines_give_one_notification(self) -> None:
        dup = [_ev(SHOT10_ANIM, time="10:05:01"), _ev(SHOT10_ANIM, time="10:05:40")]
        feed = personal_feed(dup, project=PROJECT, scope="self", favorites=ALICE_FAVS, assigned=set())
        self.assertEqual(len(feed), 1)

    def test_followed_shot_does_not_match_an_asset(self) -> None:
        favs = [f"{PROJECT}|char/utah|*"]
        self.assertIsNone(reason_for(EVENTS[2], project=PROJECT, favorites=favs, assigned=set()))


if __name__ == "__main__":
    unittest.main()
