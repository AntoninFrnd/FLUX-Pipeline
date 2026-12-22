"""GET /locations: read side of the Locations contract (bricks milestone 1, step 6, ADR 0096).

Entity + traits -> published path / versions, served by the provider the registry
injects (native today). Paths only: bytes never go through the API.

  GET /locations/{project}/{kind}/{name}?step=&task=&variant=&format=&version=&parent=
      -> the resolved location (version: last by default, or vNNN), 404 when unpublished
  GET /locations/{project}/{kind}/{name}/versions?step=&task=&variant=&format=&parent=
      -> published versions, oldest first
"""

from __future__ import annotations

# providers.wire returns bare dicts and is not in the style gate yet.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownParameterType=false
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

# providers first: it puts the flux_contracts brick on sys.path in dev.
from providers import registry, wire

# isort: split
from flux_contracts import EntityRef, Locations, Traits, Version
from utils.project_utils import project_exists

router = APIRouter(route_class=registry.ProviderRoute)


def _args(
    project: str,
    kind: str,
    name: str,
    parent: str | None,
    step: str,
    task: str | None,
    variant: str | None,
    fmt: str | None,
) -> tuple[EntityRef, Traits]:
    if not project_exists(project):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")
    if not step:
        raise HTTPException(status_code=400, detail="step requis (ex. step=geo)")
    values = {"step": step}
    if task:
        values["task"] = task
    if variant:
        values["variant"] = variant
    if fmt:
        values["format"] = fmt
    try:
        return wire.ref_of(project, kind, name, parent), Traits(values)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _padding(provider: Locations) -> int:
    return int(getattr(provider, "padding", 3))


@router.get("/{project}/{kind}/{name}")
def resolve_location(
    project: str,
    kind: str,
    name: str,
    step: str = "",
    task: str | None = None,
    variant: str | None = None,
    format: str | None = None,
    version: str = "last",
    parent: str | None = None,
    provider: Locations = Depends(registry.locations),
) -> dict[str, Any]:
    ref, traits = _args(project, kind, name, parent, step, task, variant, format)
    try:
        wanted = Version.parse(version)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    location = provider.resolve(ref, traits, wanted)
    if location is None:
        raise HTTPException(status_code=404, detail=f"Rien de publie pour {name} ({step}, {version})")
    return wire.location_json(location, _padding(provider))


@router.get("/{project}/{kind}/{name}/versions")
def list_versions(
    project: str,
    kind: str,
    name: str,
    step: str = "",
    task: str | None = None,
    variant: str | None = None,
    format: str | None = None,
    parent: str | None = None,
    provider: Locations = Depends(registry.locations),
) -> dict[str, Any]:
    ref, traits = _args(project, kind, name, parent, step, task, variant, format)
    pad = _padding(provider)
    return {
        "ref": wire.ref_json(ref),
        "traits": dict(traits.values),
        "versions": [wire.version_json(v, pad) for v in provider.list_versions(ref, traits)],
    }
