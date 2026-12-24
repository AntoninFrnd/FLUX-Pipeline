"""/locations: read side of the Locations contract, and the lock of the live version.

Entity + traits -> published path / versions, served by the provider the registry
injects (native today). Paths only: bytes never go through the API.

  GET /locations/{project}/{kind}/{name}?step=&task=&variant=&format=&version=&parent=
      -> the resolved location (version: live by default, or vNNN), 404 when unpublished
  GET /locations/{project}/{kind}/{name}/versions?step=&task=&variant=&format=&parent=
      -> published versions, oldest first
  GET, PUT, DELETE /locations/{project}/{kind}/{name}/live?step=&task=&variant=&parent=
      -> the live version of the task: shown, locked on a version, following the publishes again.
         No format: a lock covers them all.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from core.publish_store.live_lock import MissingFormatsError
from fastapi import APIRouter, Depends, HTTPException

# providers first: it puts the flux_contracts brick on sys.path in dev.
from features.roles.api import RoleError
from providers import live_versions, registry, wire

# isort: split
from flux_contracts import EntityRef, Locations, Traits, Version
from pydantic import BaseModel
from utils.project_utils import project_exists

router = APIRouter(route_class=registry.ProviderRoute)


class LockRequest(BaseModel):
    version: str
    reason: str = ""
    accept_missing: bool = False  # lock although the version lacks a format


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


def _task_address(
    project: str,
    kind: str,
    name: str,
    step: str = "",
    task: str | None = None,
    variant: str | None = None,
    parent: str | None = None,
) -> tuple[EntityRef, Traits]:
    return _args(project, kind, name, parent, step, task, variant, None)


@contextmanager
def _refusals() -> Generator[None, None, None]:
    """The HTTP answer of each reason not to show or change the live version."""
    try:
        yield
    except live_versions.NotPublishedError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RoleError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except MissingFormatsError as exc:
        raise HTTPException(status_code=409, detail={"missing_formats": exc.formats}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        reason = f"live n'a pas bougé, un fichier est ouvert dans un logiciel ou refusé : {exc}"
        raise HTTPException(status_code=503, detail=reason) from exc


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
    version: str = "live",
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


@router.get("/{project}/{kind}/{name}/live")
def show_live(address: tuple[EntityRef, Traits] = Depends(_task_address)) -> dict[str, Any]:
    with _refusals():
        return live_versions.to_json(live_versions.show(*address))


@router.put("/{project}/{kind}/{name}/live")
def lock_live(body: LockRequest, address: tuple[EntityRef, Traits] = Depends(_task_address)) -> dict[str, Any]:
    with _refusals():
        state = live_versions.lock(*address, body.version, body.reason, accept_missing=body.accept_missing)
        return live_versions.to_json(state)


@router.delete("/{project}/{kind}/{name}/live")
def unlock_live(address: tuple[EntityRef, Traits] = Depends(_task_address)) -> dict[str, Any]:
    with _refusals():
        return live_versions.to_json(live_versions.unlock(*address))
