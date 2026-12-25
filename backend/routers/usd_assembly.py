"""/usd-assembly: what the assembled USD of an asset, a decor or a shot loads, and the versions chosen for a shot.

GET    /usd-assembly/{project}/{kind}/{name}?parent=
GET    /usd-assembly/{project}/shot/{name}/elements?parent=       -> [{"name", "asset", "prim"}] to publish one by one
POST   /usd-assembly/{project}/asset/{name}/use-live              the live versions, although they do not go together
GET    /usd-assembly/{project}/asset/{name}/variants              -> [{"set", "name", "is_default", "retired"}]
POST   /usd-assembly/{project}/asset/{name}/variants              {"set", "name", "retired"} -> the same list
POST   /usd-assembly/{project}/shot/{name}/assemble?parent=
POST   /usd-assembly/{project}/shot/{name}/choice?parent=         {"line", "version", "reason"}
DELETE /usd-assembly/{project}/shot/{name}/choice?parent=&line=
    -> {"files", "waiting": [{code, message, where}], "lines", "assets"}, as it is after the change.
404 for an unknown entity, 403 without the right to edit it, 409 when it cannot be assembled this way.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from core import config
from fastapi import APIRouter, Depends, HTTPException

# providers first: it puts the flux_contracts brick on sys.path in dev.
from providers import registry, wire
from pydantic import BaseModel

# isort: split
from features.roles import api as roles
from features.usd import assembly_view, asset_component, asset_variants, shot_assembly, shot_elements
from features.usd.assembly_view import AssemblyView
from features.usd.reassembly import not_followed
from flux_contracts import Entities
from flux_usd import BuildReport, UsdFileError
from utils.project_utils import get_project_path, project_exists

router = APIRouter(route_class=registry.ProviderRoute)


class ChoiceRequest(BaseModel):
    line: str
    version: str
    """`vNNN`, or `live` to show this task and still follow its publishes."""
    reason: str


class RetireRequest(BaseModel):
    set: str
    name: str
    retired: bool


@router.get("/{project}/{kind}/{name}")
def read_assembly(
    project: str,
    kind: str,
    name: str,
    parent: str | None = None,
    entities: Entities = Depends(registry.entities),
) -> dict[str, Any]:
    if kind == "shot":
        return _answer(_view_shot(*_find_shot(project, name, parent, entities)))
    if kind != "asset":
        raise HTTPException(status_code=404, detail=f"Ni un asset ni un shot : {kind}")
    _require_project(project)
    try:
        return _answer(assembly_view.view_asset(get_project_path(project), name))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{project}/asset/{name}/use-live")
def use_live_versions(project: str, name: str) -> dict[str, Any]:
    _require_project(project)
    folder = get_project_path(project)
    _write(project, lambda: asset_component.use_live_versions(folder, name))
    return _answer(assembly_view.view_asset(folder, name))


@router.get("/{project}/asset/{name}/variants")
def read_variants(project: str, name: str) -> list[dict[str, Any]]:
    _require_project(project)
    try:
        return [asdict(variant) for variant in asset_variants.list_variants(get_project_path(project), name)]
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{project}/asset/{name}/variants")
def retire_variant(project: str, name: str, request: RetireRequest) -> list[dict[str, Any]]:
    _require_project(project)
    folder = get_project_path(project)
    change = asset_variants.retire_variant if request.retired else asset_variants.restore_variant
    _write(project, lambda: change(folder, name, request.set, request.name))
    return read_variants(project, name)


@router.get("/{project}/shot/{name}/elements")
def read_elements(
    project: str, name: str, parent: str | None = None, entities: Entities = Depends(registry.entities)
) -> list[dict[str, Any]]:
    try:
        elements = shot_elements.find_cast_elements(*_find_shot(project, name, parent, entities))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [asdict(element) for element in elements]


@router.post("/{project}/shot/{name}/assemble")
def assemble_shot(
    project: str, name: str, parent: str | None = None, entities: Entities = Depends(registry.entities)
) -> dict[str, Any]:
    return _change_shot(_find_shot(project, name, parent, entities), shot_assembly.assemble_shot)


@router.post("/{project}/shot/{name}/choice")
def choose_version(
    project: str,
    name: str,
    request: ChoiceRequest,
    parent: str | None = None,
    entities: Entities = Depends(registry.entities),
) -> dict[str, Any]:
    if not request.reason.strip():
        raise HTTPException(status_code=400, detail="Dis pourquoi ce plan garde cette version")

    def choose(folder: Path, sequence: str, shot: str) -> BuildReport:
        by = config.get_current_user() or ""
        return shot_assembly.choose_shot_version(
            folder, sequence, shot, request.line, request.version, by=by, reason=request.reason.strip()
        )

    return _change_shot(_find_shot(project, name, parent, entities), choose)


@router.delete("/{project}/shot/{name}/choice")
def release_version(
    project: str, name: str, line: str, parent: str | None = None, entities: Entities = Depends(registry.entities)
) -> dict[str, Any]:
    def release(folder: Path, sequence: str, shot: str) -> BuildReport:
        return shot_assembly.release_shot_version(folder, sequence, shot, line)

    return _change_shot(_find_shot(project, name, parent, entities), release)


# ── Shot ───────────────────────────────────────────────────────────────────────


def _find_shot(project: str, name: str, parent: str | None, entities: Entities) -> tuple[Path, str, str]:
    """The folder of the project, the sequence and the shot."""
    _require_project(project)
    try:
        shot = wire.ref_of(project, "shot", name, parent)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if shot.parent is None:
        raise HTTPException(status_code=400, detail=f"Séquence du shot {name} non précisée")
    if entities.get_entity(shot) is None:
        raise HTTPException(status_code=404, detail=f"Shot introuvable : {name}")
    return get_project_path(project), shot.parent.name, shot.name


def _view_shot(folder: Path, sequence: str, shot: str) -> AssemblyView:
    try:
        return assembly_view.view_shot(folder, sequence, shot)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _change_shot(shot: tuple[Path, str, str], change: Callable[[Path, str, str], BuildReport]) -> dict[str, Any]:
    _write(shot[0].name, lambda: change(*shot))
    return _answer(_view_shot(*shot))


# ── Write ──────────────────────────────────────────────────────────────────────


def _write(project: str, change: Callable[[], BuildReport]) -> None:
    # The same right as the casting: both say what everybody sees.
    if not roles.may_act(project) or not roles.can(project, "edit_entity"):
        raise HTTPException(status_code=403, detail=f"Ton rôle dans {project} ne permet pas de changer cet assemblage")
    try:
        report = change()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except UsdFileError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not report.files:
        raise HTTPException(status_code=409, detail=" ; ".join(not_followed(report, "")))


# ── Answer ─────────────────────────────────────────────────────────────────────


def _require_project(project: str) -> None:
    if not project_exists(project):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")


def _answer(view: AssemblyView) -> dict[str, Any]:
    answer = asdict(view)
    for line in answer["lines"]:
        if line["lock"] is not None:
            del line["lock"]["version"]  # already the "live" of the line
    return answer
