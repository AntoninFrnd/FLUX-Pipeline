"""Profile contract: what a key is called, how it looks, in which order it shows."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, runtime_checkable

from .keys import split_key


@dataclass(frozen=True, slots=True)
class ProfileEntry:
    """Display data of one key. Empty strings mean "no value", the UI picks a fallback."""

    key: str
    label: str
    plural: str = ""
    icon: str = ""
    color: str = ""
    order: int = 0

    def __post_init__(self) -> None:
        split_key(self.key)  # validates the domain:value form


@dataclass(frozen=True, slots=True)
class Profile:
    """Read-only set of entries, indexed by key."""

    entries: Mapping[str, ProfileEntry] = field(default_factory=dict[str, ProfileEntry])

    def __post_init__(self) -> None:
        for key, entry in self.entries.items():
            if key != entry.key:
                raise ValueError(f"profile entry stored under {key!r} has key {entry.key!r}")
        object.__setattr__(self, "entries", MappingProxyType(dict(self.entries)))

    @classmethod
    def from_entries(cls, entries: list[ProfileEntry] | tuple[ProfileEntry, ...]) -> Profile:
        return cls({entry.key: entry for entry in entries})

    def get(self, key: str) -> ProfileEntry | None:
        return self.entries.get(key)

    def label(self, key: str) -> str:
        """Label of ``key``; an unknown key shows its value part, never fails."""
        entry = self.entries.get(key)
        if entry is not None and entry.label:
            return entry.label
        return split_key(key)[1]

    def plural(self, key: str) -> str:
        entry = self.entries.get(key)
        if entry is not None and entry.plural:
            return entry.plural
        return self.label(key)

    def domain(self, domain: str) -> list[ProfileEntry]:
        """Entries of one domain (``step``, ``class``...), sorted by order then key."""
        found = [e for e in self.entries.values() if split_key(e.key)[0] == domain]
        return sorted(found, key=lambda e: (e.order, e.key))


@runtime_checkable
class ProfileProvider(Protocol):
    def get_profile(self, project: str | None = None) -> Profile:
        """Global profile when ``project`` is None, else merged with that project's overrides."""
        ...
