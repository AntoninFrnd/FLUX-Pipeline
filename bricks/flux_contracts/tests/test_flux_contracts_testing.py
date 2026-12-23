"""The reusable contract suites run green on a minimal in-memory provider.

Keeps flux_contracts.testing honest without any FLUX backend: a provider that only
follows the protocols must pass them.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_BRICK = Path(__file__).resolve().parents[1]
if str(_BRICK) not in sys.path:
    sys.path.insert(0, str(_BRICK))

from flux_contracts import (  # noqa: E402
    LIVE,
    Entity,
    EntityRef,
    Location,
    Person,
    Profile,
    ProfileEntry,
    Project,
    Task,
    Traits,
    Version,
    assignee_matches,
)
from flux_contracts.testing import (  # noqa: E402
    EntitiesContractTests,
    LocationsContractTests,
    PersonsContractTests,
    ProfileProviderContractTests,
)

P = "DEMO"
ASSET = EntityRef(P, "entity:asset", "HERO")
SEQ = EntityRef(P, "entity:sequence", "SQ010")
SHOT = EntityRef(P, "entity:shot", "SH010", SEQ)
GEO = Traits({"step": "step:geo"})
PUBLISHED = {(ASSET, GEO): (1, 2)}


class MemoryEntities:
    def __init__(self) -> None:
        self._entities = [Entity(ASSET, "1", "type:char"), Entity(SEQ, "2"), Entity(SHOT, "3")]
        self._tasks = {ASSET: [Task(ASSET, "MODEL", ("step:geo",), assignees=("Ada Rigger",))]}

    def list_projects(self):
        return [Project(P)]

    def list_entities(self, project, kind=None, parent=None):
        return [
            e
            for e in self._entities
            if e.ref.project == project
            and (kind is None or e.ref.kind == kind)
            and (parent is None or e.ref.parent == parent)
        ]

    def get_entity(self, ref):
        return next((e for e in self._entities if e.ref == ref), None)

    def list_tasks(self, ref):
        return list(self._tasks.get(ref, []))

    def list_project_tasks(self, project, assignee=None, kind=None):
        return [
            t
            for e in self.list_entities(project, kind)
            for t in self.list_tasks(e.ref)
            if assignee is None or assignee_matches(t, assignee)
        ]


class MemoryLocations:
    def resolve(self, ref, traits, version=LIVE):
        numbers = PUBLISHED.get((ref, traits))
        if not numbers:
            return None
        number = numbers[-1] if version.is_live else version.number
        if number not in numbers:
            return None
        return Location(ref, traits, f"/demo/{ref.name}_v{number:03d}.usd", LIVE if version.is_live else version)

    def list_versions(self, ref, traits):
        return [Version(n) for n in PUBLISHED.get((ref, traits), ())]


class MemoryProfile:
    def get_profile(self, project=None):
        entries = [ProfileEntry(k, k.split(":")[1].title()) for k in ("entity:asset", "entity:sequence", "entity:shot")]
        if project:
            entries.append(ProfileEntry("type:char", "Chara"))
        return Profile.from_entries(entries)


class MemoryPersons:
    _people = (
        Person("Ada Rigger", "Ada Rigger", "ada@example.com", ("Rigging",)),
        Person("bob", "Bob Animator", "bob@example.com"),
    )

    def list_persons(self, project):
        return list(self._people) if project == P else []


class MemoryPersonsContract(PersonsContractTests, unittest.TestCase):
    def setUp(self) -> None:
        self.persons = MemoryPersons()
        self.project = P


class MemoryEntitiesContract(EntitiesContractTests, unittest.TestCase):
    def setUp(self) -> None:
        self.entities = MemoryEntities()
        self.project = P
        self.asset_ref = ASSET
        self.shot_ref = SHOT
        self.missing_ref = EntityRef(P, "entity:asset", "NOBODY")


class MemoryLocationsContract(LocationsContractTests, unittest.TestCase):
    def setUp(self) -> None:
        self.locations = MemoryLocations()
        self.published_ref = ASSET
        self.published_traits = GEO
        self.unpublished_traits = Traits({"step": "step:rig"})


class MemoryProfileContract(ProfileProviderContractTests, unittest.TestCase):
    def setUp(self) -> None:
        self.profile_provider = MemoryProfile()
        self.project = P


if __name__ == "__main__":
    unittest.main()
