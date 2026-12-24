"""FLUX contracts: interfaces only, no business logic, no I/O (ADR on FLUX bricks)."""

from .entities import Entities, Entity, EntityRef, Project, Task, assignee_matches
from .keys import KEY_SEPARATOR, make_key, split_key
from .locations import LIVE, Location, Locations, Traits, Version
from .persons import Person, Persons, resolve_person
from .profile import Profile, ProfileEntry, ProfileProvider

__version__ = "0.1.0"

__all__ = [
    "KEY_SEPARATOR",
    "LIVE",
    "Entities",
    "Entity",
    "EntityRef",
    "Location",
    "Locations",
    "Person",
    "Persons",
    "Profile",
    "ProfileEntry",
    "ProfileProvider",
    "Project",
    "Task",
    "Traits",
    "Version",
    "assignee_matches",
    "make_key",
    "resolve_person",
    "split_key",
]
