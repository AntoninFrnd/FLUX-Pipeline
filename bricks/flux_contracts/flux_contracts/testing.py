"""Reusable contract tests: every provider (native, Kitsu...) runs the same checks.

Mix a class into ``unittest.TestCase`` and set the listed attributes in ``setUp``::

    class TestMyEntities(EntitiesContractTests, unittest.TestCase):
        def setUp(self):
            self.entities = MyEntities(...)
            self.project = "DEMO"
            ...

The mixins are not TestCases themselves, so a test loader never runs them unbound.
"""

from __future__ import annotations

import unittest
from typing import TYPE_CHECKING

from .entities import Entities, Entity, EntityRef, Project, Task, assignee_matches
from .keys import split_key
from .locations import LAST, Location, Locations, Traits, Version
from .persons import Person, Persons, resolve_person
from .profile import Profile, ProfileProvider

REQUIRED_ENTITY_KINDS = ("entity:asset", "entity:sequence", "entity:shot")

# The type checker sees the mixins as TestCases (so self.assert* is known); at runtime they stay plain classes,
# which keeps a test loader from collecting them unbound.
if TYPE_CHECKING:
    _MixinBase = unittest.TestCase
else:
    _MixinBase = object


class EntitiesContractTests(_MixinBase):
    """Needs: ``entities``; ``project`` (str); ``asset_ref`` (an asset with >= 1 task);
    ``shot_ref`` (a shot whose ``parent`` is its sequence); ``missing_ref`` (absent)."""

    entities: Entities
    project: str
    asset_ref: EntityRef
    shot_ref: EntityRef
    missing_ref: EntityRef

    def test_entities_protocol(self) -> None:
        self.assertIsInstance(self.entities, Entities)

    def test_list_projects_has_project(self) -> None:
        projects = self.entities.list_projects()
        self.assertTrue(all(isinstance(p, Project) for p in projects))
        self.assertIn(self.project, [p.name for p in projects])

    def test_list_entities_by_kind(self) -> None:
        assets = self.entities.list_entities(self.project, kind=self.asset_ref.kind)
        self.assertTrue(all(isinstance(e, Entity) for e in assets))
        self.assertTrue(all(e.ref.kind == self.asset_ref.kind for e in assets))
        self.assertTrue(all(e.ref.project == self.project for e in assets))
        self.assertIn(self.asset_ref, [e.ref for e in assets])

    def test_list_entities_all_kinds(self) -> None:
        refs = [e.ref for e in self.entities.list_entities(self.project)]
        self.assertIn(self.asset_ref, refs)
        self.assertIn(self.shot_ref, refs)
        self.assertIn(self.shot_ref.parent, refs)

    def test_list_entities_by_parent(self) -> None:
        children = self.entities.list_entities(self.project, parent=self.shot_ref.parent)
        self.assertIn(self.shot_ref, [e.ref for e in children])
        self.assertTrue(all(e.ref.parent == self.shot_ref.parent for e in children))

    def test_get_entity_round_trip(self) -> None:
        sequence_ref = self.shot_ref.parent
        if sequence_ref is None:
            self.fail("shot_ref needs its sequence as parent")
        for ref in (self.asset_ref, self.shot_ref, sequence_ref):
            entity = self.entities.get_entity(ref)
            if entity is None:
                self.fail(f"entity not found: {ref}")
            self.assertEqual(entity.ref, ref)

    def test_get_missing_entity(self) -> None:
        self.assertIsNone(self.entities.get_entity(self.missing_ref))

    def test_list_tasks(self) -> None:
        tasks = self.entities.list_tasks(self.asset_ref)
        self.assertTrue(tasks)
        for task in tasks:
            self.assertIsInstance(task, Task)
            self.assertEqual(task.entity, self.asset_ref)
            self.assertTrue(all(split_key(s)[0] == "step" for s in task.steps))

    def test_list_tasks_missing(self) -> None:
        self.assertEqual(self.entities.list_tasks(self.missing_ref), [])

    # list_project_tasks = the union of list_tasks over the project's entities.

    def test_project_tasks_are_the_union(self) -> None:
        expected: set[tuple[EntityRef, str, str]] = set()
        for entity in self.entities.list_entities(self.project):
            for task in self.entities.list_tasks(entity.ref):
                expected.add(_task_id(task))
        found = self.entities.list_project_tasks(self.project)
        self.assertTrue(all(isinstance(t, Task) for t in found))
        ids = [_task_id(t) for t in found]
        self.assertEqual(len(ids), len(set(ids)), "a task is listed twice")
        self.assertEqual({_task_id(t) for t in found}, expected)
        self.assertTrue(any(t.entity == self.asset_ref for t in found))

    def test_project_tasks_by_kind(self) -> None:
        found = self.entities.list_project_tasks(self.project, kind=self.asset_ref.kind)
        self.assertTrue(found)
        self.assertTrue(all(t.entity.kind == self.asset_ref.kind for t in found))
        everything = self.entities.list_project_tasks(self.project)
        self.assertEqual(
            {_task_id(t) for t in found}, {_task_id(t) for t in everything if t.entity.kind == self.asset_ref.kind}
        )

    def test_project_tasks_by_assignee(self) -> None:
        everything = self.entities.list_project_tasks(self.project)
        names: set[str] = set()
        for task in everything:
            names.update(task.assignees)
        for name in names:
            for asked in (name, f"  {name.upper()} "):
                found = self.entities.list_project_tasks(self.project, assignee=asked)
                self.assertTrue(found, asked)
                self.assertEqual(
                    {_task_id(t) for t in found}, {_task_id(t) for t in everything if assignee_matches(t, name)}
                )
        self.assertEqual(self.entities.list_project_tasks(self.project, assignee="nobody-at-all-x"), [])

    def test_project_tasks_unknown_project(self) -> None:
        self.assertEqual(self.entities.list_project_tasks("__no_such_project__"), [])


def _task_id(task: Task) -> tuple[EntityRef, str, str]:
    return (task.entity, task.name, task.id)


class LocationsContractTests(_MixinBase):
    """Needs: ``locations``; ``published_ref`` + ``published_traits`` (>= 1 version
    published); ``unpublished_traits`` (nothing published for ``published_ref``)."""

    locations: Locations
    published_ref: EntityRef
    published_traits: Traits
    unpublished_traits: Traits

    def test_locations_protocol(self) -> None:
        self.assertIsInstance(self.locations, Locations)

    def test_list_versions(self) -> None:
        versions = self.locations.list_versions(self.published_ref, self.published_traits)
        self.assertTrue(versions)
        self.assertNotIn(LAST, versions)
        self.assertEqual(versions, sorted(versions, key=Version.sort_key))

    def test_resolve_last(self) -> None:
        loc = self.locations.resolve(self.published_ref, self.published_traits)
        if not isinstance(loc, Location):
            self.fail(f"last version not resolved: {loc!r}")
        self.assertEqual(loc.ref, self.published_ref)
        self.assertEqual(loc.traits, self.published_traits)
        versions = self.locations.list_versions(self.published_ref, self.published_traits)
        self.assertTrue(loc.version.is_last or loc.version in versions)

    def test_resolve_each_version(self) -> None:
        for version in self.locations.list_versions(self.published_ref, self.published_traits):
            loc = self.locations.resolve(self.published_ref, self.published_traits, version)
            if loc is None:
                self.fail(f"version not resolved: {version}")
            self.assertEqual(loc.version, version)

    def test_unpublished(self) -> None:
        self.assertIsNone(self.locations.resolve(self.published_ref, self.unpublished_traits))
        self.assertEqual(self.locations.list_versions(self.published_ref, self.unpublished_traits), [])

    def test_unknown_version(self) -> None:
        versions = self.locations.list_versions(self.published_ref, self.published_traits)
        numbers = [v.number for v in versions if v.number is not None]
        beyond = Version(max(numbers) + 1)
        self.assertIsNone(self.locations.resolve(self.published_ref, self.published_traits, beyond))


class PersonsContractTests(_MixinBase):
    """Needs: ``persons`` (a Persons provider); ``project`` (str, with >= 1 person)."""

    persons: Persons
    project: str

    def test_persons_protocol(self) -> None:
        self.assertIsInstance(self.persons, Persons)

    def test_list_persons(self) -> None:
        people = self.persons.list_persons(self.project)
        self.assertTrue(people)
        self.assertTrue(all(isinstance(p, Person) for p in people))
        keys = [p.key.casefold() for p in people]
        self.assertEqual(len(keys), len(set(keys)), "two persons share a key")

    def test_each_key_resolves_to_its_person(self) -> None:
        people = self.persons.list_persons(self.project)
        for person in people:
            self.assertEqual(resolve_person(people, f" {person.key.upper()} "), person)

    def test_persons_unknown_project(self) -> None:
        self.assertEqual(self.persons.list_persons("__no_such_project__"), [])


class ProfileProviderContractTests(_MixinBase):
    """Needs: ``profile_provider``; ``project`` (str)."""

    profile_provider: ProfileProvider
    project: str

    def test_profile_protocol(self) -> None:
        self.assertIsInstance(self.profile_provider, ProfileProvider)

    def test_global_profile_has_entity_kinds(self) -> None:
        profile = self.profile_provider.get_profile()
        self.assertIsInstance(profile, Profile)
        for key in REQUIRED_ENTITY_KINDS:
            self.assertIsNotNone(profile.get(key), key)
            self.assertTrue(profile.label(key))

    def test_project_profile_extends_global(self) -> None:
        global_keys = set(self.profile_provider.get_profile().entries)
        project_keys = set(self.profile_provider.get_profile(self.project).entries)
        self.assertLessEqual(global_keys, project_keys)

    def test_every_entry_has_label(self) -> None:
        for entry in self.profile_provider.get_profile(self.project).entries.values():
            self.assertTrue(entry.label, entry.key)
