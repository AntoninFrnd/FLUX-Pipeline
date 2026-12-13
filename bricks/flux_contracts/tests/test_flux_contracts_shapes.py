"""Shape tests of flux_contracts: value objects, key rules, protocol conformance."""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

_BRICK = Path(__file__).resolve().parents[1]
if str(_BRICK) not in sys.path:
    sys.path.insert(0, str(_BRICK))

from flux_contracts import (  # noqa: E402
    LAST,
    Entities,
    Entity,
    EntityRef,
    Location,
    Locations,
    Person,
    Profile,
    ProfileEntry,
    ProfileProvider,
    Project,
    Task,
    Traits,
    Version,
    assignee_matches,
    make_key,
    resolve_person,
    split_key,
)

ASSET = "entity:asset"
SEQ = "entity:sequence"
SHOT = "entity:shot"


class _MemoryProvider:
    """Smallest in-memory provider: proves the protocols can be implemented as written."""

    def __init__(self) -> None:
        seq = EntityRef("BRICKS", SEQ, "SQ010")
        self.entities = [
            Entity(EntityRef("BRICKS", ASSET, "UTAH"), id="a_1", type="type:char"),
            Entity(seq, id="q_1"),
            Entity(EntityRef("BRICKS", SHOT, "SH010", parent=seq), id="s_1"),
        ]
        self.tasks = [
            Task(self.entities[0].ref, "MODEL", steps=("step:GEO",), id="t_1"),
        ]

    def get_profile(self, project=None):
        return Profile.from_entries([ProfileEntry("step:GEO", "Model", "Models")])

    def list_projects(self):
        return [Project("BRICKS")]

    def list_entities(self, project, kind=None, parent=None):
        return [
            e
            for e in self.entities
            if e.ref.project == project
            and (kind is None or e.ref.kind == kind)
            and (parent is None or e.ref.parent == parent)
        ]

    def get_entity(self, ref):
        return next((e for e in self.entities if e.ref == ref), None)

    def list_tasks(self, ref):
        return [t for t in self.tasks if t.entity == ref]

    def list_project_tasks(self, project, assignee=None, kind=None):
        return [
            t
            for e in self.list_entities(project, kind)
            for t in self.list_tasks(e.ref)
            if assignee is None or assignee_matches(t, assignee)
        ]

    def resolve(self, ref, traits, version=LAST):
        number = 2 if version.is_last else version.number
        return Location(ref, traits, f"/p/{ref.name}/v{number:03d}", Version(number))

    def list_versions(self, ref, traits):
        return [Version(1), Version(2)]


class KeysTest(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(make_key("step", "anim"), "step:anim")
        self.assertEqual(split_key("step:anim"), ("step", "anim"))

    def test_value_may_hold_separator(self):
        self.assertEqual(split_key("status:a:b"), ("status", "a:b"))

    def test_invalid(self):
        for bad in ("anim", ":anim", "step:", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                split_key(bad)
        with self.assertRaises(ValueError):
            make_key("a:b", "c")


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.profile = Profile.from_entries(
            [
                ProfileEntry("type:props", "Prop", "Props", order=2),
                ProfileEntry("type:char", "Character", "Characters", icon="user", order=1),
                ProfileEntry("step:GEO", "Model"),
            ]
        )

    def test_label_and_plural(self):
        self.assertEqual(self.profile.label("type:char"), "Character")
        self.assertEqual(self.profile.plural("type:char"), "Characters")
        self.assertEqual(self.profile.plural("step:GEO"), "Model")  # no plural: label

    def test_unknown_key_falls_back_to_value(self):
        self.assertEqual(self.profile.label("step:LIGHT"), "LIGHT")

    def test_domain_sorted_by_order(self):
        self.assertEqual([e.key for e in self.profile.domain("type")], ["type:char", "type:props"])

    def test_read_only(self):
        with self.assertRaises(TypeError):
            self.profile.entries["x:y"] = ProfileEntry("x:y", "Y")  # type: ignore[index]

    def test_mismatched_key_rejected(self):
        with self.assertRaises(ValueError):
            Profile({"type:char": ProfileEntry("type:props", "Prop")})
        with self.assertRaises(ValueError):
            ProfileEntry("CHAR", "Character")


class EntitiesShapeTest(unittest.TestCase):
    def test_ref_is_a_value(self):
        seq = EntityRef("BRICKS", SEQ, "SQ010")
        a = EntityRef("BRICKS", SHOT, "SH010", parent=seq)
        b = EntityRef("BRICKS", SHOT, "SH010", parent=EntityRef("BRICKS", SEQ, "SQ010"))
        self.assertEqual(a, b)
        self.assertEqual(len({a, b}), 1)
        self.assertEqual(a.path(), (seq, a))

    def test_ref_rules(self):
        with self.assertRaises(ValueError):
            EntityRef("BRICKS", "asset", "UTAH")  # kind must be an entity key
        with self.assertRaises(ValueError):
            EntityRef("BRICKS", SHOT, "SH010", parent=EntityRef("OTHER", SEQ, "SQ010"))
        with self.assertRaises(ValueError):
            EntityRef("", ASSET, "UTAH")

    def test_entity_and_task_hashable_and_frozen(self):
        ref = EntityRef("BRICKS", ASSET, "UTAH")
        entity = Entity(ref, id="a_1", type="type:char", attributes={"tags": "hero"})
        task = Task(ref, "MODEL", steps=["step:GEO"], status="status:WIP", attributes={"x": 1})
        hash(entity)
        hash(task)
        self.assertEqual(task.steps, ("step:GEO",))
        with self.assertRaises(TypeError):
            entity.attributes["tags"] = "other"  # type: ignore[index]

    def test_task_assignees(self):
        ref = EntityRef("BRICKS", ASSET, "UTAH")
        self.assertEqual(Task(ref, "MODEL").assignees, ())
        task = Task(ref, "MODEL", assignees=["ALICE", "BOB"])
        self.assertEqual(task.assignees, ("ALICE", "BOB"))
        hash(task)
        with self.assertRaises(TypeError):
            Task(ref, "MODEL", assignees="ALICE")  # one string would split into letters
        with self.assertRaises(ValueError):
            Task(ref, "MODEL", assignees=("ALICE", ""))

    def test_assignee_matches(self):
        task = Task(EntityRef("BRICKS", ASSET, "UTAH"), "MODEL", assignees=("Alice  Doe", "bob"))
        for who in ("alice doe", " ALICE DOE ", "Bob"):
            self.assertTrue(assignee_matches(task, who), who)
        for who in ("", "  ", "alice", "Alice Doe Jr"):
            self.assertFalse(assignee_matches(task, who), who)

    def test_sequence_in_episode(self):
        ep = EntityRef("BRICKS", "entity:episode", "EP01")
        seq = EntityRef("BRICKS", SEQ, "SQ010", parent=ep)
        shot = EntityRef("BRICKS", SHOT, "SH010", parent=seq)
        self.assertEqual(shot.path(), (ep, seq, shot))
        other = EntityRef("BRICKS", SEQ, "SQ010", parent=EntityRef("BRICKS", "entity:episode", "EP02"))
        self.assertNotEqual(seq, other)
        self.assertNotEqual(seq, EntityRef("BRICKS", SEQ, "SQ010"))

    def test_key_domains_checked(self):
        ref = EntityRef("BRICKS", ASSET, "UTAH")
        with self.assertRaises(ValueError):
            Entity(ref, type="step:GEO")
        with self.assertRaises(ValueError):
            Task(ref, "MODEL", steps=("type:char",))
        with self.assertRaises(ValueError):
            Task(ref, "MODEL", status="WIP")


class LocationsShapeTest(unittest.TestCase):
    def test_version_parse_and_label(self):
        self.assertTrue(Version.parse("last").is_last)
        self.assertTrue(Version.parse("latest").is_last)
        self.assertEqual(Version.parse("v003"), Version(3))
        self.assertEqual(Version(3).label(), "v003")
        self.assertEqual(Version(3).label(padding=4), "v0003")
        self.assertEqual(LAST.label(), "last")
        for bad in ("3", "v", "v0", "vx"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Version.parse(bad)

    def test_version_sort_puts_last_at_the_end(self):
        versions = [LAST, Version(10), Version(2)]
        self.assertEqual(sorted(versions, key=Version.sort_key), [Version(2), Version(10), LAST])

    def test_traits_value_semantics(self):
        a = Traits({"step": "GEO", "instance": "null"})
        b = Traits({"instance": "null", "step": "GEO"})
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertEqual(a.get("step"), "GEO")
        with self.assertRaises(ValueError):
            Traits({"step": 3})  # type: ignore[dict-item]

    def test_location_needs_a_path(self):
        with self.assertRaises(ValueError):
            Location(EntityRef("BRICKS", ASSET, "UTAH"), Traits(), "")


class PersonsShapeTest(unittest.TestCase):
    ADA = Person("ada", "Ada Rigger", "ada.r@studio.test", ["Rigging"])
    BOB = Person("Bob Animator", "Bob Animator", "bob@studio.test")

    def test_person_shape(self):
        self.assertEqual(self.ADA.departments, ("Rigging",))
        self.assertEqual(self.ADA.display_name, "Ada Rigger")
        self.assertEqual(Person("ada").display_name, "ada")
        for bad in ("", " ada"):
            with self.assertRaises(ValueError):
                Person(bad)
        with self.assertRaises(TypeError):
            Person("ada", departments="Rigging")

    def test_resolve_order(self):
        people = [self.ADA, self.BOB]
        self.assertIs(resolve_person(people, " ADA "), self.ADA)
        self.assertIs(resolve_person(people, "ada.r@studio.test"), self.ADA)
        self.assertIs(resolve_person(people, "ADA.R"), self.ADA)
        self.assertIs(resolve_person(people, "bob"), self.BOB)
        self.assertIs(resolve_person(people, "ada  rigger"), self.ADA)
        self.assertIsNone(resolve_person(people, "carol"))
        self.assertIsNone(resolve_person(people, "  "))

    def test_key_wins_over_other_fields(self):
        # "bob" is Carl's key and Bob's email login: the key level answers first.
        carl = Person("bob", "Carl")
        self.assertIs(resolve_person([self.BOB, carl], "bob"), carl)

    def test_ambiguous_level_is_none(self):
        twins = [Person("a1", "Sam Doe"), Person("a2", "Sam Doe")]
        self.assertIsNone(resolve_person(twins, "sam doe"))


class ProtocolConformanceTest(unittest.TestCase):
    def test_memory_provider_satisfies_all_protocols(self):
        provider = _MemoryProvider()
        self.assertIsInstance(provider, ProfileProvider)
        self.assertIsInstance(provider, Entities)
        self.assertIsInstance(provider, Locations)

    def test_object_without_methods_is_rejected(self):
        self.assertNotIsInstance(object(), Entities)
        self.assertNotIsInstance(object(), Locations)

    def test_memory_provider_round_trip(self):
        provider = _MemoryProvider()
        seq = EntityRef("BRICKS", SEQ, "SQ010")
        shots = provider.list_entities("BRICKS", kind=SHOT, parent=seq)
        self.assertEqual([e.ref.name for e in shots], ["SH010"])
        utah = EntityRef("BRICKS", ASSET, "UTAH")
        self.assertEqual(provider.get_entity(utah).type, "type:char")
        self.assertEqual([t.name for t in provider.list_tasks(utah)], ["MODEL"])
        loc = provider.resolve(utah, Traits({"step": "GEO"}))
        self.assertEqual(loc.version, Version(2))


class PurityTest(unittest.TestCase):
    """Contracts stay stdlib only, with no file or network module imported."""

    FORBIDDEN = frozenset(
        {"os", "io", "pathlib", "shutil", "socket", "subprocess", "urllib", "http", "sqlite3", "json"}
    )

    def test_imports_are_stdlib_and_io_free(self):
        package = _BRICK / "flux_contracts"
        for source in package.glob("*.py"):
            tree = ast.parse(source.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    roots = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    roots = [(node.module or "").split(".")[0]]
                else:
                    continue
                for root in roots:
                    with self.subTest(file=source.name, module=root):
                        self.assertTrue(root == "__future__" or root in sys.stdlib_module_names)
                        self.assertNotIn(root, self.FORBIDDEN)


if __name__ == "__main__":
    unittest.main()
