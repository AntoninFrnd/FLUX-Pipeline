"""GET /entities: read side of the Entities contract (bricks milestone 1, step 6, ADR 0096).

Served by the provider the registry injects (per project from pipe.yaml, native by default).
The existing asset browser routes (/production, /usd/*, /files/.../browse) stay as they are: they read tokens.json
and the disk, which the contracts do not model. Bricks and the Kitsu adapter read here.

  GET /entities/{project}?kind=&parent=            list (kind: asset|episode|sequence|shot)
  GET /entities/{project}/{kind}/{name}?parent=    one entity, 404 when absent
  GET /entities/{project}/{kind}/{name}/tasks      its tasks (a shot: own + inherited)
  GET /entities/{project}/tasks?assignee=&kind=    every task of the project in one read
  GET /entities/{project}/persons                  people who can be assigned (Persons contract)
?assignee= is first resolved through the project's persons (key, email, email login, full
name: flux_contracts.resolve_person), so a FLUX login finds its tasks when the pipe names
people otherwise; an unresolved value filters on the raw name as before.
A shot is addressed with ?parent=<sequence> (<episode>/<sequence> in a series), a
sequence of an episode with ?parent=<episode> (see providers/wire.py).
The project is checked through the provider (its list_projects), not on the FLUX disk,
so a project that exists only in Kitsu is served once the Kitsu provider is injected.
"""

from __future__ import annotations

# providers.wire returns bare dicts and is not in the style gate yet.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownParameterType=false
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

# providers first: it puts the flux_contracts brick on sys.path in dev.
from providers import registry, wire

# isort: split
from flux_contracts import Entities, EntityRef, Persons, resolve_person

router = APIRouter(route_class=registry.ProviderRoute)


def check_project(provider: Entities, project: str) -> None:
    """404 unless *provider* lists *project* (exact name match)."""
    if not any(p.name == project for p in provider.list_projects()):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")


def _ref(provider: Entities, project: str, kind: str, name: str, parent: str | None) -> EntityRef:
    check_project(provider, project)
    try:
        return wire.ref_of(project, kind, name, parent)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project}")
def list_entities(
    project: str,
    kind: str | None = None,
    parent: str | None = None,
    provider: Entities = Depends(registry.entities),
) -> dict[str, Any]:
    """Entities of *project*, filtered by *kind* and/or *parent*. Without *kind*, *parent*
    is a sequence; list the sequences of an episode with kind=sequence&parent=<episode>."""
    check_project(provider, project)
    try:
        key = wire.kind_key(kind) if kind else None
        parent_ref = wire.parent_ref(project, kind or "shot", parent)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    found = provider.list_entities(project, key, parent_ref)
    return {"project": project, "kind": key, "entities": [wire.entity_json(e) for e in found]}


@router.get("/{project}/tasks")
def list_project_tasks(
    project: str,
    assignee: str | None = None,
    kind: str | None = None,
    provider: Entities = Depends(registry.entities),
    people: Persons = Depends(registry.persons),
) -> dict[str, Any]:
    """Every task of *project* in one read, narrowed to an entity *kind* (bare, as in the
    other routes) and to an *assignee* (case and spacing ignored), resolved through the
    project's persons first. ``person`` is the resolved person key, or null."""
    check_project(provider, project)
    try:
        key = wire.kind_key(kind) if kind else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    person = resolve_person(people.list_persons(project), assignee) if assignee else None
    who = person.key if person is not None else assignee
    tasks = provider.list_project_tasks(project, assignee=who, kind=key)
    return {
        "project": project,
        "kind": key,
        "assignee": assignee,
        "person": person.key if person is not None else None,
        "tasks": [wire.task_json(t) for t in tasks],
    }


@router.get("/{project}/persons")
def list_persons(
    project: str,
    provider: Entities = Depends(registry.entities),
    people: Persons = Depends(registry.persons),
) -> dict[str, Any]:
    """People who can be assigned on *project*; ``key`` is the name used in task assignees."""
    check_project(provider, project)
    return {"project": project, "persons": [wire.person_json(p) for p in people.list_persons(project)]}


@router.get("/{project}/{kind}/{name}")
def get_entity(
    project: str,
    kind: str,
    name: str,
    parent: str | None = None,
    provider: Entities = Depends(registry.entities),
) -> dict[str, Any]:
    ref = _ref(provider, project, kind, name, parent)
    entity = provider.get_entity(ref)
    if entity is None:
        raise HTTPException(status_code=404, detail=f"Entite introuvable : {name}")
    return wire.entity_json(entity)


@router.get("/{project}/{kind}/{name}/tasks")
def list_tasks(
    project: str,
    kind: str,
    name: str,
    parent: str | None = None,
    provider: Entities = Depends(registry.entities),
) -> dict[str, Any]:
    ref = _ref(provider, project, kind, name, parent)
    if provider.get_entity(ref) is None:
        raise HTTPException(status_code=404, detail=f"Entite introuvable : {name}")
    return {"entity": wire.ref_json(ref), "tasks": [wire.task_json(t) for t in provider.list_tasks(ref)]}
