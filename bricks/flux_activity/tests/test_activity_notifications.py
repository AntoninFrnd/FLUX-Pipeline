"""Personal notifications with a small file name reader: reasons, assignments, one project only."""

from __future__ import annotations

import unittest

from flux_activity.core.notifications import assignments, followed_shots, personal_feed, reason_for
from flux_activity.core.ports import PlainNames

PROJECT = "PROJ"
PRODUCTION = {
    "sequences": [{"id": "s1", "name": "010"}],
    "shots": [
        {
            "seq_id": "s1",
            "name": "0010",
            "steps": [{"name": "anim", "step_tokens": ["anim"]}],
            "step_details": {"anim": {"assignee": "bob"}},
        },
        {
            "seq_id": "s1",
            "name": "0020",
            "steps": [{"name": "lighting", "step_tokens": ["light"]}],
            "step_details": {"lighting|main": {"assignee": "CARL, ALICE"}},
        },
    ],
    "assets": [{"type": "char", "name": "utah", "steps": [{"name": "geo", "step_tokens": []}]}],
}
SHOT10_ANIM = "proj_sq010_sh0010_anim_main"
SHOT20_LIGHT = "proj_sq010_sh0020_light_main"
UTAH_GEO = "proj_char_utah_geo_main"


def parse(filename: str) -> dict | None:
    """Enough of the FLUX file name rule for these tests: project_(sqSEQ_shSHOT | type_name)_step_task."""
    parts = filename.split("_")
    if len(parts) != 5:
        return None
    if parts[1].startswith("sq"):
        return {"is_shot": True, "seq": parts[1][2:], "shot": parts[2][2:], "step": parts[3], "task": parts[4]}
    return {"is_shot": False, "type": parts[1], "name": parts[2], "step": parts[3], "task": parts[4]}


def event(filename: str, project: str = PROJECT, time: str = "10:00") -> dict:
    return {
        "user": "CARL",
        "action": "publish",
        "file": filename,
        "project": project,
        "date": "2026-12-14",
        "time": time,
    }


EVENTS = [event(SHOT10_ANIM, time="10:05"), event(SHOT20_LIGHT, time="10:04"), event(UTAH_GEO, time="10:03")]


class NotificationTests(unittest.TestCase):
    def reason(self, entry: dict, favorites: list[str], assigned: set | None = None) -> str | None:
        return reason_for(entry, project=PROJECT, favorites=favorites, assigned=assigned or set(), parse_file=parse)

    def test_assignments_by_row_name_and_step_tokens(self) -> None:
        names = PlainNames()
        self.assertEqual(assignments(PRODUCTION, "Bob", names), {("010/0010", "anim")})
        self.assertEqual(assignments(PRODUCTION, "alice", names), {("010/0020", "lighting"), ("010/0020", "light")})
        self.assertEqual(assignments(PRODUCTION, "", names), set())

    def test_reasons_strongest_first(self) -> None:
        self.assertEqual(self.reason(EVENTS[0], [f"{PROJECT}|010/0010|*"]), "followed_shot")
        self.assertEqual(self.reason(EVENTS[2], [f"{PROJECT}|char/utah|geo|main"]), "favorite")
        self.assertIsNone(self.reason(EVENTS[2], [f"{PROJECT}|char/utah|geo|sculpt"]))
        self.assertIsNone(self.reason(EVENTS[2], [f"{PROJECT}|char/utah|*"]))
        self.assertEqual(self.reason(EVENTS[1], [], {("010/0020", "light")}), "assigned")

    def test_other_project_never_leaks(self) -> None:
        other = event(SHOT10_ANIM, project="OTHER")
        self.assertIsNone(self.reason(other, ["OTHER|010/0010|*"]))

    def test_feed_scopes_and_duplicate_lines(self) -> None:
        names = PlainNames()
        common = {"project": PROJECT, "favorites": [f"{PROJECT}|010/0010|*"], "names": names, "parse_file": parse}
        events = [*EVENTS, event(SHOT10_ANIM, time="10:05"), event(SHOT10_ANIM, project="OTHER")]

        mine = personal_feed(events, scope="self", assigned=set(), **common)
        everything = personal_feed(events, scope="global", assigned=set(), **common)

        self.assertEqual([entry["reason"] for entry in mine], ["followed_shot"])
        self.assertEqual([entry["reason"] for entry in everything], ["followed_shot", None, None])

    def test_two_comments_of_the_same_minute_are_both_kept(self) -> None:
        said = [{**event(SHOT10_ANIM), "action": "comment", "text": text} for text in ("one", "two", "two")]
        feed = personal_feed(
            said, project=PROJECT, scope="global", favorites=[], assigned=set(), names=PlainNames(), parse_file=parse
        )
        self.assertEqual([entry["text"] for entry in feed], ["one", "two"])

    def test_followed_shots_of_the_project_only_and_unique(self) -> None:
        favorites = [f"{PROJECT}|010/0010|*", f"{PROJECT}|010/0010|*", f"{PROJECT}|char/utah|geo", "OTHER|020/0010|*"]
        self.assertEqual(followed_shots(favorites, PROJECT), [("010", "0010")])


if __name__ == "__main__":
    unittest.main()
