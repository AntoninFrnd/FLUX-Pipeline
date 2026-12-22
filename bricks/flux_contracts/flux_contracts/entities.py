"""Entities contract: fixed shape Project > Entity (typed, nested) > Task (step).

Names of kinds, types and steps are profile keys (``entity:asset``, ``type:char``,
``step:anim``); the host pipe maps its own vocabulary onto them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, runtime_checkable

from .keys import split_key


def _check_key(key: str, domain: str) -> None:
    if split_key(key)[0] != domain:
        raise ValueError(f"expected a {domain!r} key, got {key!r}")


def _frozen(mapping: Mapping[str, object]) -> Mapping[str, object]:
    return MappingProxyType(dict(mapping))


@dataclass(frozen=True, slots=True)
class Project:
    name: str
    label: str = ""

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("project name must be non-empty")


@dataclass(frozen=True, slots=True)
class EntityRef:
    """Logical address of an entity: project, kind key, name, optional parent (shot in a
    sequence, sequence in an episode).

    A ref is a value, comparable and hashable; it carries no backend id, so the same ref
    works against any provider. The parent is part of the address: SQ010 in EP01 and
    SQ010 in EP02 are two refs.
    """

    project: str
    kind: str
    name: str
    parent: EntityRef | None = None

    def __post_init__(self) -> None:
        if not self.project or not self.name:
            raise ValueError("entity ref needs a project and a name")
        _check_key(self.kind, "entity")
        if self.parent is not None and self.parent.project != self.project:
            raise ValueError("entity parent must belong to the same project")

    def path(self) -> tuple[EntityRef, ...]:
        """Chain from the root entity down to this one."""
        chain: list[EntityRef] = []
        node: EntityRef | None = self
        while node is not None:
            chain.append(node)
            node = node.parent
        return tuple(reversed(chain))


@dataclass(frozen=True, slots=True)
class Entity:
    """An entity as a provider returns it. ``id`` is the provider's own id, opaque to bricks."""

    ref: EntityRef
    id: str = ""
    type: str | None = None
    attributes: Mapping[str, object] = field(default_factory=dict[str, object], hash=False)

    def __post_init__(self) -> None:
        if self.type is not None:
            _check_key(self.type, "type")
        object.__setattr__(self, "attributes", _frozen(self.attributes))


@dataclass(frozen=True, slots=True)
class Task:
    """Work on an entity, attached to one or more steps (a FLUX task may publish several).

    ``assignees`` are the people on the task, in the provider's order (empty = nobody).
    """

    entity: EntityRef
    name: str
    steps: tuple[str, ...] = ()
    id: str = ""
    order: int = 0
    status: str | None = None
    assignees: tuple[str, ...] = ()
    attributes: Mapping[str, object] = field(default_factory=dict[str, object], hash=False)

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("task name must be non-empty")
        if isinstance(self.assignees, str):
            raise TypeError("assignees is a sequence of names, not a single string")
        object.__setattr__(self, "assignees", tuple(self.assignees))
        for assignee in self.assignees:
            if not isinstance(assignee, str) or not assignee:
                raise ValueError(f"assignees must be non-empty names, got {self.assignees!r}")
        object.__setattr__(self, "steps", tuple(self.steps))
        for step in self.steps:
            _check_key(step, "step")
        if self.status is not None:
            _check_key(self.status, "status")
        object.__setattr__(self, "attributes", _frozen(self.attributes))


def normalize_name(name: str) -> str:
    """*name* with case and spacing ignored, so two spellings of one person compare equal."""
    return " ".join(name.split()).casefold()


def assignee_matches(task: Task, assignee: str) -> bool:
    """``assignee`` is one of ``task.assignees``, case and spacing ignored
    ("Alice  Doe" == "alice doe"). An empty ``assignee`` matches nothing."""
    who = normalize_name(assignee)
    return bool(who) and any(normalize_name(a) == who for a in task.assignees)


@runtime_checkable
class Entities(Protocol):
    """Read side of the entity tree. Writes come in a later milestone."""

    def list_projects(self) -> list[Project]: ...

    def list_entities(self, project: str, kind: str | None = None, parent: EntityRef | None = None) -> list[Entity]:
        """Entities of ``project``, filtered by kind key and/or direct parent."""
        ...

    def get_entity(self, ref: EntityRef) -> Entity | None: ...

    def list_tasks(self, ref: EntityRef) -> list[Task]: ...

    def list_project_tasks(self, project: str, assignee: str | None = None, kind: str | None = None) -> list[Task]:
        """Every task of ``project`` in one read: the union of ``list_tasks`` over the
        project's entities, narrowed to the entity kind key ``kind`` and to the tasks whose
        assignees match ``assignee`` (``assignee_matches``). Unknown project = ``[]``."""
        ...
