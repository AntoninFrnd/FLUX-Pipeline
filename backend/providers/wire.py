# JSON shapes of the flux_contracts values, shared by the contract routes.
#
# Pure functions, no I/O. Kinds in URLs are bare (``asset``, ``episode``, ``sequence``,
# ``shot``); payloads carry full keys (``entity:asset``, ``type:char``, ``step:geo``).
# ``?parent=`` is the ancestor chain, root first, joined by "/": a shot is
# ``?parent=SQ010`` or, in a series, ``?parent=EP01/SQ010``; a sequence of an episode
# is ``?parent=EP01``.

from __future__ import annotations

from typing import Any

from flux_contracts import (
    Entity,
    EntityRef,
    Location,
    Person,
    Task,
    Version,
    make_key,
)

ENTITY_KINDS = ("asset", "episode", "sequence", "shot")
_EPISODE, _SEQUENCE, _SHOT = (make_key("entity", k) for k in ("episode", "sequence", "shot"))


def kind_key(kind: str) -> str:
    """``asset`` or ``entity:asset`` -> ``entity:asset``; ValueError on an unknown kind."""
    value = kind.split(":", 1)[1] if kind.startswith("entity:") else kind
    if value not in ENTITY_KINDS:
        raise ValueError(f"unknown entity kind: {kind!r} (expected one of {', '.join(ENTITY_KINDS)})")
    return make_key("entity", value)


def _segments(parent: str | None) -> list[str]:
    parts = [p.strip() for p in (parent or "").split("/")]
    if parent and not all(parts):
        raise ValueError(f"empty name in ?parent={parent!r}")
    return parts if parent else []


def parent_ref(project: str, kind: str, parent: str | None) -> EntityRef | None:
    """Ref of the parent of an entity of *kind* from ``?parent=``: a sequence (optionally
    in an episode) for a shot, an episode for a sequence. ValueError on a wrong depth."""
    key = kind_key(kind)
    parts = _segments(parent)
    if not parts:
        return None
    if key == _SHOT and len(parts) <= 2:
        episode = EntityRef(project, _EPISODE, parts[0]) if len(parts) == 2 else None
        return EntityRef(project, _SEQUENCE, parts[-1], episode)
    if key == _SEQUENCE and len(parts) == 1:
        return EntityRef(project, _EPISODE, parts[0])
    raise ValueError(f"?parent={parent!r} does not address the parent of a {kind}")


def ref_of(project: str, kind: str, name: str, parent: str | None = None) -> EntityRef:
    """Ref from URL parts. A shot needs *parent* (its sequence, ``EP/SQ`` in a series)."""
    key = kind_key(kind)
    if key == _SHOT and not parent:
        raise ValueError("a shot needs its sequence: ?parent=<sequence> or <episode>/<sequence>")
    return EntityRef(project, key, name, parent_ref(project, kind, parent))


def ref_json(ref: EntityRef | None) -> dict[str, Any] | None:
    if ref is None:
        return None
    return {"project": ref.project, "kind": ref.kind, "name": ref.name, "parent": ref_json(ref.parent)}


def entity_json(entity: Entity) -> dict[str, Any]:
    return {"ref": ref_json(entity.ref), "id": entity.id, "type": entity.type, "attributes": dict(entity.attributes)}


def task_json(task: Task) -> dict[str, Any]:
    return {
        "entity": ref_json(task.entity),
        "name": task.name,
        "steps": list(task.steps),
        "id": task.id,
        "order": task.order,
        "status": task.status,
        "assignees": list(task.assignees),
        "attributes": dict(task.attributes),
    }


def person_json(person: Person) -> dict[str, Any]:
    return {
        "key": person.key,
        "full_name": person.full_name,
        "display_name": person.display_name,
        "email": person.email,
        "departments": list(person.departments),
        "id": person.id,
    }


def version_json(version: Version, padding: int = 3) -> dict[str, Any]:
    return {"number": version.number, "label": version.label(padding)}


def location_json(location: Location, padding: int = 3) -> dict[str, Any]:
    return {
        "ref": ref_json(location.ref),
        "traits": dict(location.traits.values),
        "path": location.path,
        "version": version_json(location.version, padding),
    }
