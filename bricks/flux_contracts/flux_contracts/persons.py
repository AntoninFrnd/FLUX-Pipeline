"""Persons contract: the people of a project, so a FLUX login finds its tasks on any pipe.

``Person.key`` is the name the same provider writes in ``Task.assignees`` (a FLUX login,
a Kitsu desktop login or full name...). The UI shows ``display_name``; "my tasks" turns
the FLUX user into a key with ``resolve_person`` before filtering tasks.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from .entities import normalize_name


@dataclass(frozen=True, slots=True)
class Person:
    """A person as a provider returns it. ``id`` is the provider's own id, opaque to bricks.
    ``departments`` are display labels (a Department contract comes when a view needs it)."""

    key: str
    full_name: str = ""
    email: str = ""
    departments: tuple[str, ...] = ()
    id: str = ""

    def __post_init__(self) -> None:
        if not self.key or self.key != self.key.strip():
            raise ValueError(f"person key must be a trimmed non-empty name, got {self.key!r}")
        if isinstance(self.departments, str):
            raise TypeError("departments is a sequence of labels, not a single string")
        object.__setattr__(self, "departments", tuple(self.departments))

    @property
    def display_name(self) -> str:
        return self.full_name or self.key


def _email_login(email: str) -> str:
    return email.split("@", 1)[0] if "@" in email else ""


def resolve_person(persons: Iterable[Person], who: str) -> Person | None:
    """The person *who* names, case and spacing ignored, tried in this order: key, full
    email, email login (part before "@"), full name. A level matching two persons is
    ambiguous and resolves to None rather than guessing; so does an empty *who*."""
    target = normalize_name(who)
    if not target:
        return None
    people = list(persons)
    levels: tuple[Callable[[Person], str], ...] = (
        lambda p: p.key,
        lambda p: p.email,
        lambda p: _email_login(p.email),
        lambda p: p.full_name,
    )
    for field_of in levels:
        found: list[Person] = []
        for person in people:
            value = field_of(person)
            if value and normalize_name(value) == target:
                found.append(person)
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            return None
    return None


@runtime_checkable
class Persons(Protocol):
    def list_persons(self, project: str) -> list[Person]:
        """People who can be assigned on *project*, keys unique. Unknown project = ``[]``."""
        ...
