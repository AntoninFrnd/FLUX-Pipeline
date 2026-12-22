"""GET /pipe/{project}: which provider serves each contract for a project, and its active bricks
(bricks, the maintainer 2026-11-29). The front reads it to switch a non-native project to a read-only view.

Always 200 for a valid project name: an unusable pipe.yaml (invalid file, Kitsu token
missing from the environment) comes back in ``error`` instead of a 503, so the front can
show why the contract routes refuse the project. Never returns the token, only whether
its variable is set.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, HTTPException
from providers import registry
from providers.manifest import CONTRACTS, NATIVE, ManifestError, load_manifest

router = APIRouter()


@router.get("/{project}")
def get_pipe(project: str) -> dict[str, Any]:
    path = registry.manifest_path(project)
    if path is None:
        raise HTTPException(status_code=400, detail=f"Nom de projet invalide : {project}")
    manifest, error = NATIVE, None
    has_file = path.is_file()
    if has_file:
        try:
            manifest = load_manifest(path)
        except ManifestError as exc:
            error = str(exc)
    kitsu = None
    if manifest.kitsu is not None:
        token_set = bool(os.environ.get(manifest.kitsu.token_env, "").strip())
        kitsu = {"url": manifest.kitsu.url, "token_env": manifest.kitsu.token_env, "token_set": token_set}
        if not token_set and error is None:
            try:
                manifest.kitsu.token()
            except ManifestError as exc:
                error = str(exc)
    providers = {c: manifest.provider(c) for c in CONTRACTS}
    return {
        "project": project,
        "manifest": has_file,
        "providers": providers,
        "native": error is None and all(v == "native" for v in providers.values()),
        "bricks": list(manifest.bricks),
        "kitsu": kitsu,
        "error": error,
    }
