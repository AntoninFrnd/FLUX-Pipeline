"""/usd-assembly: what the assembled USD of an asset or a shot loads today. Read only.

GET /usd-assembly/{project}/{kind}/{name}?parent=
    -> {"files": [...], "waiting": ["code: message"], "lines": [...]}; 404 for an unknown entity.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

# providers first: it puts the flux_contracts brick on sys.path in dev.
from providers import registry, wire

# isort: split
from features.usd import assembly_view
from flux_contracts import Entities
from utils.project_utils import get_project_path, project_exists

router = APIRouter(route_class=registry.ProviderRoute)


@router.get("/{project}/{kind}/{name}")
def read_assembly(
    project: str,
    kind: str,
    name: str,
    parent: str | None = None,
    entities: Entities = Depends(registry.entities),
) -> dict[str, Any]:
    if not project_exists(project):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")

    if kind == "shot":
        try:
            shot = wire.ref_of(project, kind, name, parent)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if entities.get_entity(shot) is None:
            raise HTTPException(status_code=404, detail=f"Shot introuvable : {name}")
        view = assembly_view.view_shot()
    elif kind == "asset":
        try:
            view = assembly_view.view_asset(get_project_path(project), name)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    else:
        raise HTTPException(status_code=404, detail=f"Ni un asset ni un shot : {kind}")

    answer = asdict(view)
    for line in answer["lines"]:
        if line["lock"] is not None:
            del line["lock"]["version"]  # already the "live" of the line
    return answer
