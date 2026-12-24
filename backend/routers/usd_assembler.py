# routers/usd_assembler.py — the /usd routes: publishes, component, assembly and shot stage.
#
# pxr is heavy and, on Windows, can abort a worker thread on teardown, so it must
# NOT load at sidecar boot: the builders (which pull pxr) are imported lazily inside
# the handlers, and the long compose/write runs in a thread via run_in_executor.

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import config
from core.logger import get_logger
from core.paths import get_project_path

log = get_logger(__name__)
router = APIRouter()

def _resolve_project(project: str | None) -> tuple[str, Path]:
    """Return (project_name, project_path) for *project* or the last active one."""
    name = project or config.get_last_project()
    if not name:
        raise HTTPException(status_code=400, detail="no project selected")
    path = get_project_path(name)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"project not found: {name}")
    return name, path


@router.get("/layers")
async def list_usd_layers(
    asset: str, step: str, task: str = "", variant: str = "", project: str | None = None
) -> dict:
    """List published layered-USD versions of *asset*/*step* (component slots).

    Feeds the frontend slot editor's version dropdown. Pure python (no pxr): the
    FluxResolver only globs the published layout. An unresolvable identity (asset
    with no type, nothing published yet) returns an empty version map rather than
    an error, so the editor degrades gracefully while the user is still typing.
    """
    name, resolver = _resolver_for(project)
    from features.usd_assembler.resolve.base import ResolveError

    try:
        versions = resolver.list_layer_versions(asset, step, task, variant)
    except ResolveError as exc:
        log.info("USD layers: %s (asset '%s', step '%s')", exc, asset, step)
        versions = {}
    except Exception as exc:  # unexpected — surface as a 400
        log.exception("list layers failed")
        raise HTTPException(status_code=400, detail=str(exc))

    return {"project": name, "asset": asset, "step": step, "versions": versions}


@router.get("/departments")
async def list_usd_departments() -> dict:
    """The one department table (ADR 0019): step -> department + what FLUX exports.
    The Publisher reads it so backend and UI can never disagree."""
    from features.usd_export.departments import (
        DEPARTMENT_ORDER, SHOT_EXPORT_CONTENT, publisher_table,
    )

    return {"steps": publisher_table(), "order": DEPARTMENT_ORDER,
            "shot_steps": SHOT_EXPORT_CONTENT}


@router.get("/composition")
async def get_usd_composition(file: str, project: str | None = None) -> dict:
    """Read-only composition of a published USD entry: prims (type, kind, variants,
    references) and the layers it uses. Feeds the USD page "Composition" view."""
    _, project_path = _resolve_project(project)
    from core.paths import is_subpath

    # Security S5: only files of the project can be inspected (the UI passes absolute
    # paths coming from /usd/library, a relative one is taken under the project).
    raw = Path(file)
    target = raw if raw.is_absolute() else (project_path / file)
    if not is_subpath(target.resolve(), project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorise")
    from features.usd_assembler.inspect import composition

    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, lambda: composition(target))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        log.exception("composition failed")
        raise HTTPException(status_code=400, detail=str(exc))


def _resolver_for(project: str | None):
    """Build a FluxResolver for *project* (or the active one). Pure python, no pxr."""
    name, project_path = _resolve_project(project)
    from features.usd_assembler.resolve.flux_resolver import FluxResolver

    return name, FluxResolver(project_path)


@router.get("/steps")
async def list_usd_steps(asset: str, project: str | None = None) -> dict:
    """Steps published under *asset*: feeds the slot step combobox."""
    name, resolver = _resolver_for(project)
    return {"project": name, "asset": asset, "steps": resolver.list_steps(asset)}


@router.get("/tasks")
async def list_usd_tasks(asset: str, step: str = "", project: str | None = None) -> dict:
    """Tasks published for *asset* (optionally scoped to *step*)."""
    name, resolver = _resolver_for(project)
    return {"project": name, "asset": asset, "step": step,
            "tasks": resolver.list_tasks(asset, step)}


@router.get("/variants")
async def list_usd_variants(
    asset: str, step: str, task: str = "", project: str | None = None
) -> dict:
    """Variants published for *asset*/*step* (optionally one *task*)."""
    name, resolver = _resolver_for(project)
    return {"project": name, "asset": asset, "step": step, "task": task,
            "variants": resolver.list_variants(asset, step, task)}


class ComponentRefreshRequest(BaseModel):
    name: str
    project: str | None = None
    user: str = ""


class ComponentCreateRequest(BaseModel):
    name: str
    steps: list[str] = []
    blocks: list[str] | None = None     # ADR 0024: model / look / rig when omitted
    project: str | None = None
    user: str = ""


class ComponentSaveRequest(BaseModel):
    name: str
    recipe: dict                    # see features/usd_assembler/component_recipe.py
    project: str | None = None
    user: str = ""


class ComponentCheckRequest(BaseModel):
    name: str
    version: str = "live"
    active: dict[str, bool] = {}    # the importer's own toggles (never saved in the component)
    previous: dict[str, bool] | None = None   # toggles before the click (exclusivity winner)
    project: str | None = None


def _library(project_path: Path) -> dict:
    from features.usd_assembler.library import build_library

    return build_library(project_path)


@router.get("/library")
async def get_usd_library(project: str | None = None) -> dict:
    """Existing components (ADR 0018) and assemblies of the project (A2 default view)."""
    name, project_path = _resolve_project(project)
    loop = asyncio.get_running_loop()
    try:
        lib = await loop.run_in_executor(None, lambda: _library(project_path))
    except Exception as exc:
        log.exception("USD library failed")
        raise HTTPException(status_code=400, detail=str(exc))
    return {"project": name, **lib}


@router.get("/asset")
async def get_usd_asset(name: str, project: str | None = None) -> dict:
    """Component / assembly of one asset (its "USD" task in the Production tab)."""
    project_name, project_path = _resolve_project(project)
    loop = asyncio.get_running_loop()
    try:
        from features.usd_assembler.library import asset_usd

        res = await loop.run_in_executor(None, lambda: asset_usd(project_path, name))
    except Exception as exc:
        log.exception("USD asset %s failed", name)
        raise HTTPException(status_code=400, detail=str(exc))
    return {"project": project_name, **res}


def _component_result(res: dict | None) -> dict:
    if res is None:
        return {"ok": True, "changed": False, "version": None, "warnings": []}
    return {"ok": True, "changed": True, "version": res["version"], "live": str(res["live"] or ""),
            "warnings": res.get("warnings", [])}


async def _component_call(fn) -> dict:
    loop = asyncio.get_running_loop()
    try:
        return _component_result(await loop.run_in_executor(None, fn))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        log.exception("component operation failed")
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/component/refresh")
async def refresh_usd_component(req: ComponentRefreshRequest) -> dict:
    """Re-compose an existing component from its recipe (latest publishes followed)."""
    _, project_path = _resolve_project(req.project)
    from features.usd_assembler.component_auto import refresh_component

    return await _component_call(lambda: refresh_component(project_path, req.name, user=req.user))


@router.post("/component/create")
async def create_usd_component(req: ComponentCreateRequest) -> dict:
    """Create a component by hand (ADR 0023): the steps picked by the artist."""
    _, project_path = _resolve_project(req.project)
    from features.usd_assembler.component_auto import create_component

    res = await _component_call(lambda: create_component(project_path, req.name, req.steps,
                                                         blocks=req.blocks, user=req.user))
    log.info("USD component %s created (%s)", req.name, ", ".join(req.blocks or req.steps))
    return res


@router.post("/component/add-proposed")
async def add_proposed_usd_component(req: ComponentRefreshRequest) -> dict:
    """"Tout ajouter": every proposed publish of the component's steps joins it."""
    _, project_path = _resolve_project(req.project)
    from features.usd_assembler.component_auto import add_proposed

    return await _component_call(lambda: add_proposed(project_path, req.name, user=req.user))


@router.post("/component/save")
async def save_usd_component(req: ComponentSaveRequest) -> dict:
    """New component version from its edited recipe (files, kinds, targets, proxies)."""
    _, project_path = _resolve_project(req.project)
    from features.usd_assembler.component_auto import save_component

    return await _component_call(lambda: save_component(project_path, req.name, req.recipe, user=req.user))


@router.post("/component/check")
async def check_usd_component(req: ComponentCheckRequest) -> dict:
    """Files, greyed ones and warnings of a component for the importer's current toggles."""
    _, project_path = _resolve_project(req.project)
    from features.usd_assembler.component_auto import component_files

    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None, lambda: component_files(project_path, req.name, req.version, req.active,
                                          req.previous))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class AssemblyCreateRequest(BaseModel):
    name: str
    source: str | None = None       # duplicate this assembly's current instances
    project: str | None = None
    user: str = ""


class AssemblyEditRequest(BaseModel):
    name: str
    ops: list[dict]                 # see assembly_v2.apply_ops
    project: str | None = None
    user: str = ""


def _assembly_result(res: dict | None) -> dict:
    if not res or not res.get("version"):
        return {"ok": True, "changed": False, "version": None, "warnings": (res or {}).get("warnings", [])}
    return {"ok": True, "changed": True, "version": res["version"],
            "live": str(res.get("live") or ""), "warnings": res.get("warnings", [])}


@router.post("/assembly/create")
async def create_usd_assembly(req: AssemblyCreateRequest) -> dict:
    """New versioned assembly (A3), empty or duplicated from an existing one."""
    _, project_path = _resolve_project(req.project)
    from features.usd_assembler.assembly_v2 import create_assembly

    loop = asyncio.get_running_loop()
    try:
        res = await loop.run_in_executor(None, lambda: create_assembly(
            project_path, req.name, source=req.source, user=req.user))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        log.exception("assembly create failed")
        raise HTTPException(status_code=400, detail=str(exc))
    return _assembly_result(res)


@router.post("/assembly/edit")
async def edit_usd_assembly(req: AssemblyEditRequest) -> dict:
    """Add / remove / duplicate / rename / relink / version instances: new assembly version."""
    _, project_path = _resolve_project(req.project)
    from features.usd_assembler.assembly_v2 import edit_assembly

    loop = asyncio.get_running_loop()
    try:
        res = await loop.run_in_executor(None, lambda: edit_assembly(
            project_path, req.name, req.ops, user=req.user))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        log.exception("assembly edit failed")
        raise HTTPException(status_code=400, detail=str(exc))
    return _assembly_result(res)


class LayoutPublishRequest(BaseModel):
    name: str
    dcc: str                        # "houdini" | "maya"
    project: str | None = None
    user: str = ""


@router.post("/assembly/layout/publish")
async def publish_usd_assembly_layout(req: LayoutPublishRequest) -> dict:
    """Read instance placements from the open DCC, publish the layout vNNN + LIVE,
    then a new assembly version pinned on it."""
    _, project_path = _resolve_project(req.project)
    dcc = req.dcc.lower()
    if dcc == "houdini":
        from dcc.houdini.houdini_layout import collect_layout
    elif dcc == "maya":
        from dcc.maya.maya_layout import collect_layout
    else:
        raise HTTPException(status_code=400, detail=f"DCC non gere pour le layout : {req.dcc}")
    from features.usd_assembler.layout_publish import publish_layout

    loop = asyncio.get_running_loop()
    collected = await loop.run_in_executor(None, lambda: collect_layout(req.name))
    if not collected.get("ok"):
        raise HTTPException(status_code=503, detail=collected.get("error") or f"{req.dcc} injoignable")
    placements = (collected.get("result") or {}).get("placements") or {}
    try:
        res = await loop.run_in_executor(None, lambda: publish_layout(
            project_path, req.name, placements, user=req.user, source=dcc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        log.exception("layout publish failed")
        raise HTTPException(status_code=400, detail=str(exc))
    return {**_assembly_result(res), "layout_version": res["layout_version"],
            "layout": str(res["layout"]), "placements": len(placements)}


# ── shot stage (A4, ADR 0020) ────────────────────────────────────────────────

class ShotStageRequest(BaseModel):
    seq: str
    shot: str
    project: str | None = None
    user: str = ""
    frozen: bool = False            # "figer": every layer points at its vNNN (farm)


@router.get("/shots")
async def list_usd_shots(project: str | None = None, seq: str = "", shot: str = "") -> dict:
    """Every shot of Production with its stage state, casting, animations and layers.

    seq + shot: only that shot (Production task panel), without summarising the others.
    """
    name, project_path = _resolve_project(project)
    from features.usd_assembler.shot_stage import list_shots, load_project_production, shot_summary

    def _one() -> list[dict]:
        production, _ = load_project_production(Path(project_path))
        return [shot_summary(project_path, seq, shot, production)]

    loop = asyncio.get_running_loop()
    try:
        shots = await loop.run_in_executor(
            None, _one if seq and shot else lambda: list_shots(project_path))
    except Exception as exc:
        log.exception("USD shots failed")
        raise HTTPException(status_code=400, detail=str(exc))
    return {"project": name, "shots": shots}


@router.post("/shot/generate")
async def generate_usd_shot(req: ShotStageRequest) -> dict:
    """(Re)generate the shot stage: new version only when something changed."""
    _, project_path = _resolve_project(req.project)
    from features.usd_assembler.shot_stage import write_stage

    loop = asyncio.get_running_loop()
    try:
        res = await loop.run_in_executor(None, lambda: write_stage(
            project_path, req.seq, req.shot, user=req.user, frozen=req.frozen))
    except Exception as exc:
        log.exception("shot stage failed")
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "changed": bool(res["version"]), "version": res["version"],
            "live": str(res["live"]) if res["live"] and Path(res["live"]).is_file() else "",
            "warnings": res["warnings"], "auto_cast": res["auto_cast"]}
