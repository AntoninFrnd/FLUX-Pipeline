# Provider registry: which implementation serves each flux_contracts interface.
#
# Milestone 2 (2026-11-29): the choice is per project, read from
# <DOSSIER_PROJETS>/<project>/pipe.yaml (format and rules in providers/manifest.py).
# No file, or no project in the request (GET /profile without ?project=) = native.
# An invalid manifest, or a Kitsu token missing from the environment, is a 503 on that
# project's contract routes only.
#
# Each dependency takes ``project`` from the route (path parameter on /entities and
# /locations, query on /profile). Tests still swap a provider without touching the
# routes: ``app.dependency_overrides[registry.entities] = lambda: fake``.

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from flux_contracts import Entities, Locations, Persons, ProfileProvider

from providers.kitsu import KitsuClient, KitsuEntities, KitsuError, KitsuPersons, KitsuProfile, KitsuVocab
from providers.manifest import NATIVE, Manifest, ManifestError, load_manifest, manifest_path
from providers.native import NativeEntities, NativeLocations, NativePersons, NativeProfile

_ENTITIES: Entities = NativeEntities()
_LOCATIONS: Locations = NativeLocations()
_PROFILE: ProfileProvider = NativeProfile()
_PERSONS: Persons = NativePersons()


@dataclass(frozen=True)
class _Bundle:
    entities: Entities
    locations: Locations
    profile: ProfileProvider
    persons: Persons


_NATIVE_BUNDLE = _Bundle(_ENTITIES, _LOCATIONS, _PROFILE, _PERSONS)

# project -> (manifest mtime_ns, token_env, token, bundle or the ManifestError to raise again)
_cache: dict[str, tuple[tuple[int, int], str | None, str | None, _Bundle | ManifestError]] = {}


def _build(manifest: Manifest) -> _Bundle:
    if manifest is NATIVE or all(v == "native" for v in manifest.providers.values()):
        return _NATIVE_BUNDLE
    entities, profile, persons = _ENTITIES, _PROFILE, _PERSONS
    settings = manifest.kitsu
    if settings is not None:
        client = KitsuClient(settings.url, token=settings.token())
        vocab = KitsuVocab(settings.type_map, settings.step_map, settings.status_map)
        if manifest.provider("entities") == "kitsu":
            entities = KitsuEntities(client, vocab)
            # Persons follow the entities source: the people named in its Task.assignees.
            persons = KitsuPersons(client)
        if manifest.provider("profile") == "kitsu":
            profile = KitsuProfile(client, vocab)
    return _Bundle(entities, _LOCATIONS, profile, persons)


def bundle_for(project: str | None) -> _Bundle:
    """Providers of *project*. Raises ManifestError when its pipe.yaml cannot be used.
    Rebuilt when the file changes or the Kitsu token variable changes value."""
    path = manifest_path(project) if project else None
    if project is None or path is None:
        return _NATIVE_BUNDLE
    try:
        status = path.stat()
        # The time alone is too coarse: two quick saves can share it, the size tells most of them apart.
        stamp = (status.st_mtime_ns, status.st_size)
    except OSError:
        _cache.pop(project, None)
        return _NATIVE_BUNDLE
    cached = _cache.get(project)
    if cached is not None:
        c_stamp, c_env, c_token, result = cached
        if c_stamp == stamp and (c_env is None or os.environ.get(c_env, "").strip() == c_token):
            if isinstance(result, ManifestError):
                raise result
            return result
    token_env = token = None
    try:
        manifest = load_manifest(path)
        if manifest.kitsu is not None:
            token_env = manifest.kitsu.token_env
            token = os.environ.get(token_env, "").strip()
        result = _build(manifest)
    except ManifestError as exc:
        _cache[project] = (stamp, token_env, token, exc)
        raise
    _cache[project] = (stamp, token_env, token, result)
    return result


def clear_cache() -> None:
    _cache.clear()


def _bundle_or_503(project: str | None) -> _Bundle:
    try:
        return bundle_for(project)
    except ManifestError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def entities(project: str | None = None) -> Entities:
    """Entities provider of *project* (FastAPI dependency)."""
    return _bundle_or_503(project).entities


def locations(project: str | None = None) -> Locations:
    """Locations provider of *project* (FastAPI dependency)."""
    return _bundle_or_503(project).locations


def persons(project: str | None = None) -> Persons:
    """Persons provider of *project* (FastAPI dependency): same source as its entities."""
    return _bundle_or_503(project).persons


def profile(project: str | None = None) -> ProfileProvider:
    """Profile provider of *project* (FastAPI dependency)."""
    return _bundle_or_503(project).profile


_log = logging.getLogger(__name__)


class ProviderRoute(APIRoute):
    """Route class of the contract routers: a remote provider that fails while serving
    the request (Kitsu unreachable, token refused, non-2xx) is a 503 with a clear message,
    not the generic 500. Set on the router itself (``APIRouter(route_class=...)``) so it
    holds in any app that mounts the router, tests included."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                return await handler(request)
            except KitsuError as exc:
                project = request.path_params.get("project") or request.query_params.get("project")
                where = f" pour le projet {project}" if project else ""
                _log.warning("Kitsu error on %s %s: %s", request.method, request.url.path, exc)
                return JSONResponse(
                    status_code=503,
                    content={
                        "detail": f"Kitsu indisponible{where} : {exc}",
                        "provider": "kitsu",
                    },
                )

        return guarded
