"""reconcile: publishes and disk folders become planning entities, rows and tasks; tombstones hold."""

import unittest

from flux_production.core.planning import add_sequence, default_schema
from flux_production.core.reconcile import reconcile
from flux_production.core.tombstones import remove_entity


def publish(file, date="2026-10-01", time="10:00", dest=""):
    return {"file": file, "date": date, "time": time, "dest_folder": dest}


class Reconcile(unittest.TestCase):
    def test_asset_publish_creates_asset_row_and_task(self):
        production, by_step, unmatched = reconcile(
            default_schema(), [publish("demo_char_utah_geo_modeling_main_v001.ma")]
        )
        asset = production["assets"][0]
        self.assertEqual((asset["type"], asset["name"], asset["origin"]), ("char", "utah", "auto"))
        row = asset["steps"][0]
        self.assertEqual((row["step_tokens"], row["known_tasks"]), (["geo"], ["modeling"]))
        self.assertEqual(list(by_step), [f"{asset['id']}|{row['id']}"])
        self.assertEqual(unmatched, [])

    def test_publish_of_one_character_belongs_to_the_task_of_the_shot(self):
        file = "demo_sq010_sh0100_anim_blocking_main_v001_hero01.usd"
        production, by_step, unmatched = reconcile(default_schema(), [publish(file)])
        row = production["shots"][0]["steps"][0]
        self.assertEqual((row["step_tokens"], row["known_tasks"]), (["anim"], ["blocking"]))
        self.assertEqual([event["file"] for bucket in by_step.values() for event in bucket], [file])
        self.assertEqual(unmatched, [])

    def test_unparsable_event_is_unmatched(self):
        _production, _by_step, unmatched = reconcile(default_schema(), [publish("notes.txt")])
        self.assertEqual(len(unmatched), 1)

    def test_auto_sequence_slides_between_auto_numbers_user_order_kept(self):
        production = default_schema()
        user = add_sequence(production, "050")
        reconcile(production, [publish("demo_sq030_sh0010_anim_blocking_main_v001.ma")])
        reconcile(production, [publish("demo_sq010_sh0010_anim_blocking_main_v001.ma")])
        orders = {sequence["name"]: sequence["order"] for sequence in production["sequences"]}
        self.assertEqual(orders["050"], user["order"])
        self.assertLess(orders["010"], orders["030"])

    def test_publish_before_a_deletion_does_not_bring_the_shot_back(self):
        production = default_schema()
        reconcile(production, [publish("demo_sq010_sh0020_anim_blocking_main_v001.ma", "2026-09-01")])
        remove_entity(production, "shot", "010", "0020", at="2026-09-27 14:00")
        reconcile(production, [publish("demo_sq010_sh0020_anim_blocking_main_v001.ma", "2026-09-01")])
        self.assertEqual([shot["name"] for shot in production["shots"]], [])

    def test_disk_steps_are_adopted(self):
        disk_shots = [
            {"seq": "010", "shot": None, "steps": []},
            {"seq": "010", "shot": "0010", "steps": [{"step": "anim", "tasks": ["blocking"]}]},
        ]
        production, _by_step, _unmatched = reconcile(default_schema(), [], [], disk_shots)
        shot = production["shots"][0]
        self.assertEqual(shot["steps"][0]["known_tasks"], ["blocking"])


if __name__ == "__main__":
    unittest.main()
