"""Locations contract: entity reference + traits + version -> where the bytes are.

Same idea as OpenAssetIO (entity reference + trait set) so an OpenAssetIO adapter stays
possible. Bytes never travel through this contract, only paths.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, runtime_checkable

from .entities import EntityRef

_VERSION_RE = re.compile(r"^[vV](\d+)$")


@dataclass(frozen=True, slots=True)
class Version:
    """A published version. ``number`` None means ``last`` (the moving pointer).

    Sorting: ``sorted(versions, key=Version.sort_key)`` puts ``last`` after every number.
    """

    number: int | None = None

    def __post_init__(self) -> None:
        if self.number is not None and self.number < 1:
            raise ValueError(f"version number must be >= 1, got {self.number}")

    @property
    def is_last(self) -> bool:
        return self.number is None

    def sort_key(self) -> tuple[int, int]:
        return (1, 0) if self.number is None else (0, self.number)

    @classmethod
    def parse(cls, text: str) -> Version:
        """``last`` / ``latest`` (any case) or ``vNNN``."""
        if text.strip().lower() in ("last", "latest"):
            return cls(None)
        match = _VERSION_RE.match(text.strip())
        if match is None:
            raise ValueError(f"not a version (expected last or vNNN): {text!r}")
        return cls(int(match.group(1)))

    def label(self, padding: int = 3) -> str:
        """``last`` or ``v`` + zero padded number; the padding is the provider's choice."""
        if self.number is None:
            return "last"
        return f"v{self.number:0{padding}d}"


LAST = Version(None)


@dataclass(frozen=True, slots=True)
class Traits:
    """What is asked for on an entity: ``step``, ``task``, ``variant``, ``format``... (str -> str)."""

    values: Mapping[str, str] = field(default_factory=dict[str, str])

    def __post_init__(self) -> None:
        for name, value in self.values.items():
            if not name or not isinstance(value, str):
                raise ValueError(f"trait {name!r} must have a non-empty name and a str value")
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))

    def __hash__(self) -> int:
        return hash(frozenset(self.values.items()))

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Traits) and dict(self.values) == dict(other.values)

    def get(self, name: str, default: str | None = None) -> str | None:
        return self.values.get(name, default)


@dataclass(frozen=True, slots=True)
class Location:
    """Result of a resolve: an absolute path and the concrete version it points to.

    ``version`` is the resolved number (``last`` read through to ``v003``) when the provider
    knows it, else ``LAST``.
    """

    ref: EntityRef
    traits: Traits
    path: str
    version: Version = LAST

    def __post_init__(self) -> None:
        if not self.path:
            raise ValueError("location path must be non-empty")


@runtime_checkable
class Locations(Protocol):
    def resolve(self, ref: EntityRef, traits: Traits, version: Version = LAST) -> Location | None:
        """Path of ``version`` (default ``last``); None when nothing is published."""
        ...

    def list_versions(self, ref: EntityRef, traits: Traits) -> list[Version]:
        """Published versions, oldest first, never containing ``LAST``."""
        ...
