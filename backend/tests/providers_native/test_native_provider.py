# Bricks milestone 1, step 3: the native provider passes the shared flux_contracts
# contract tests (the Kitsu adapter will run the same ones), plus FLUX-specific mapping
# checks. Data: the bricks_baseline temp project (asset char/utah with a geo/modeling
# .usda publish v001 + live, sequence 010 / shot 0010).

from __future__ import annotations

import unittest

import providers  # noqa: F401  (flux_contracts on sys.path)
from flux_contracts import LIVE, EntityRef, Traits, Version
from flux_contracts.testing import (
    EntitiesContractTests,
    LocationsContractTests,
    PersonsContractTests,
    ProfileProviderContractTests,
)

from providers.native import NativeEntities, NativeLocations, NativePersons, NativeProfile
from tests.bricks_baseline._fixture import PROJECT, BaselineProject

ASSET = EntityRef(PROJECT, "entity:asset", "utah")
SEQ = EntityRef(PROJECT, "entity:sequence", "010")
SHOT = EntityRef(PROJECT, "entity:shot", "0010", SEQ)
GEO = Traits({"step": "step:geo"})


class _Project(unittest.TestCase):
    def setUp(self) -> None:
        self.env = BaselineProject(usd=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.project = PROJECT


class NativeEntitiesContract(EntitiesContractTests, _Project):
    def setUp(self) -> None:
        super().setUp()
        self.entities = NativeEntities()
        self.asset_ref = ASSET
        self.shot_ref = SHOT
        self.missing_ref = EntityRef(PROJECT, "entity:asset", "nobody")


class NativeLocationsContract(LocationsContractTests, _Project):
    def setUp(self) -> None:
        super().setUp()
        self.locations = NativeLocations()
        self.published_ref = ASSET
        self.published_traits = GEO
        self.unpublished_traits = Traits({"step": "step:rig"})


class NativeProfileContract(ProfileProviderContractTests, _Project):
    def setUp(self) -> None:
        super().setUp()
        self.profile_provider = NativeProfile()


def _add_artist(name: str, first: str = "", last: str = "") -> None:
    from utils import user_utils

    user_utils.create_user_dir(name)
    if first or last:
        assert user_utils.write_user_data(name, {"first_name": first, "last_name": last})


class NativePersonsContract(PersonsContractTests, _Project):
    def setUp(self) -> None:
        super().setUp()
        _add_artist("ALICE", "Alice", "Doe")
        _add_artist("BOB")
        self.persons = NativePersons()

    def test_artist_fields(self) -> None:
        people = {p.key: p for p in self.persons.list_persons(PROJECT)}
        self.assertEqual(set(people), {"ALICE", "BOB"})
        self.assertEqual(people["ALICE"].display_name, "Alice Doe")
        self.assertEqual(people["BOB"].display_name, "BOB")

    def test_the_artist_of_a_subtask_works_on_the_task(self) -> None:
        from features.production import api as store

        data = store.load_production(PROJECT)
        details = {
            "model": {"assignee": "ALICE"},
            "model|sculpt": {"assignee": "BOB, ALICE"},
            "rig|face": {"assignee": "EVA"},
        }
        data["assets"][0]["step_details"] = details
        self.assertTrue(store.save_production(PROJECT, data))
        tasks = NativeEntities().list_project_tasks(PROJECT, assignee="bob")
        self.assertEqual([(task.name, task.assignees) for task in tasks], [("model", ("ALICE", "BOB"))])

    def test_every_assignee_is_a_person_key(self) -> None:
        from features.production import api as store

        data = store.load_production(PROJECT)
        data["assets"][0]["step_details"] = {"model": {"assignee": "ALICE, BOB"}}
        self.assertTrue(store.save_production(PROJECT, data))
        keys = {p.key for p in self.persons.list_persons(PROJECT)}
        assignees = {a for t in NativeEntities().list_project_tasks(PROJECT) for a in t.assignees}
        self.assertEqual(assignees, {"ALICE", "BOB"})
        self.assertLessEqual(assignees, keys)


class NativeMapping(_Project):
    def test_asset_entity(self) -> None:
        entity = NativeEntities().get_entity(ASSET)
        self.assertEqual(entity.id, "a_1")
        self.assertEqual(entity.type, "type:char")

    def test_asset_tasks(self) -> None:
        tasks = NativeEntities().list_tasks(ASSET)
        self.assertEqual(
            [(t.name, t.steps, t.order) for t in tasks], [("model", ("step:geo",), 0), ("rig", ("step:rig",), 1)]
        )

    def test_shot_detail_without_task_is_not_a_task(self) -> None:
        # Shot 0010 only has a step_details entry (no planning row): nothing is listed.
        self.assertEqual(NativeEntities().list_tasks(SHOT), [])

    def test_shot_inherits_sequence_tasks(self) -> None:
        from features.production import api as store

        data = store.load_production(PROJECT)
        data["sequences"][0]["steps"] = [{"id": "t_s", "name": "anim", "order": 0, "step_tokens": ["anim"]}]
        store.save_production(PROJECT, data)
        tasks = NativeEntities().list_tasks(SHOT)
        self.assertEqual(len(tasks), 1)
        task = tasks[0]
        self.assertEqual((task.name, task.steps), ("anim", ("step:anim",)))
        # Review data comes from the shot's own step_details.
        self.assertEqual((task.status, task.assignees), ("status:WIP", ("ALICE",)))
        self.assertTrue(task.attributes["inherited"])

    def test_project_tasks_carry_inherited_shot_tasks(self) -> None:
        from features.production import api as store

        data = store.load_production(PROJECT)
        data["sequences"][0]["steps"] = [{"id": "t_s", "name": "anim", "order": 0, "step_tokens": ["anim"]}]
        store.save_production(PROJECT, data)
        mine = NativeEntities().list_project_tasks(PROJECT, assignee="alice")
        self.assertEqual([(t.entity, t.name) for t in mine], [(SHOT, "anim")])
        everything = NativeEntities().list_project_tasks(PROJECT)
        self.assertEqual(
            [(t.entity.kind, t.name) for t in everything],
            [("entity:asset", "model"), ("entity:asset", "rig"), ("entity:sequence", "anim"), ("entity:shot", "anim")],
        )

    def test_shot_without_inheritance(self) -> None:
        from features.production import api as store

        data = store.load_production(PROJECT)
        data["sequences"][0]["steps"] = [{"id": "t_s", "name": "anim", "step_tokens": ["anim"]}]
        data["shots"][0]["inherit_steps"] = False
        store.save_production(PROJECT, data)
        self.assertEqual(NativeEntities().list_tasks(SHOT), [])

    def test_live_reads_recorded_version(self) -> None:
        loc = NativeLocations().resolve(ASSET, GEO)
        versions = NativeLocations().list_versions(ASSET, GEO)
        self.assertTrue(
            loc.path.replace("\\", "/").endswith("/live/bricks_char_utah_geo_modeling_main_live.usda"), loc.path
        )
        self.assertTrue(loc.path.startswith(str(self.env.project)))
        self.assertEqual(loc.version, versions[-1])

    def test_bare_step_and_format_traits(self) -> None:
        loc = NativeLocations().resolve(ASSET, Traits({"step": "geo", "format": "usda"}))
        self.assertIsNotNone(loc)
        self.assertIsNone(NativeLocations().resolve(ASSET, Traits({"step": "geo", "format": "abc"})))

    def test_version_file(self) -> None:
        # ADR 0097: a version is the folder vNNN/ holding <base>_vNNN.<ext>.
        loc = NativeLocations().resolve(ASSET, GEO, Version(1))
        path = loc.path.replace("\\", "/")
        self.assertTrue(path.endswith("/geo/modeling/main/v001/bricks_char_utah_geo_modeling_main_v001.usda"), path)
        self.assertEqual(loc.version, Version(1))

    def test_task_and_variant_traits(self) -> None:
        self.assertIsNotNone(
            NativeLocations().resolve(ASSET, Traits({"step": "geo", "task": "modeling", "variant": "main"}))
        )
        self.assertIsNone(NativeLocations().resolve(ASSET, Traits({"step": "geo", "task": "sculpt"})))
        self.assertIsNone(NativeLocations().resolve(ASSET, Traits({"step": "geo", "variant": "damaged"})))

    def test_no_step_trait(self) -> None:
        self.assertIsNone(NativeLocations().resolve(ASSET, Traits({})))
        self.assertEqual(NativeLocations().list_versions(ASSET, Traits({})), [])

    def test_unknown_asset(self) -> None:
        ref = EntityRef(PROJECT, "entity:asset", "nobody")
        self.assertIsNone(NativeLocations().resolve(ref, GEO, LIVE))

    def test_profile_labels(self) -> None:
        profile = NativeProfile().get_profile()
        self.assertEqual(profile.label("type:char"), "Chara")
        self.assertEqual(profile.label("status:WIP"), "En cours")
        self.assertEqual([e.key for e in profile.domain("type")][:3], ["type:char", "type:env", "type:props"])
        self.assertIsNotNone(profile.get("step:anim"))
        self.assertIsNotNone(profile.get("step:light"))

    def test_project_tokens_add_keys(self) -> None:
        from core import tokens_store as tok

        self.assertTrue(tok.add_token(self.env.project, "type", "vehicle"))
        self.assertTrue(tok.add_token(self.env.project, "step", "uv"))
        profile = NativeProfile().get_profile(PROJECT)
        self.assertEqual(profile.label("type:vehicle"), "vehicle")
        self.assertIsNotNone(profile.get("step:uv"))
        self.assertIsNone(NativeProfile().get_profile().get("type:vehicle"))


if __name__ == "__main__":
    unittest.main()
