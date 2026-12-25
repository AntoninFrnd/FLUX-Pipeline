# routers/usd_assembler.py — the /usd routes: publishes, assembled assets and decors.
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
from core.paths import get_project_path, is_subpath
from features.launcher.api import VersionNotInstalledError
from features.usd import scene_view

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


class SceneViewRequest(BaseModel):
    file: str
    project: str | None = None


@router.post("/view/prepare")
async def prepare_view() -> dict[str, bool]:
    """Build the 3D window ahead of the click. Silent: a machine without Houdini learns it at the click."""
    try:
        await asyncio.get_running_loop().run_in_executor(None, scene_view.prepare_scene_view)
    except (scene_view.NoViewerError, VersionNotInstalledError, OSError) as exc:
        log.info("3D view not prepared: %s", exc)
        return {"ready": False}
    return {"ready": True}


@router.post("/view")
async def open_view(req: SceneViewRequest) -> dict[str, bool]:
    """Show a USD file of the project in the 3D window: a shot through its camera, an asset turning freely."""
    _, project_path = _resolve_project(req.project)
    file = (project_path / req.file).resolve()
    if not is_subpath(file, project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")
    if not file.is_file() or file.suffix.lower() not in scene_view.USD_SUFFIXES:
        raise HTTPException(status_code=404, detail=f"Fichier USD introuvable : {file.name}")
    try:
        await asyncio.get_running_loop().run_in_executor(None, scene_view.open_scene_view, file)
    except VersionNotInstalledError as exc:
        detail = f"La vue 3D utilise Houdini {exc.version}, qui n'est pas installé sur cette machine"
        raise HTTPException(status_code=409, detail=detail) from exc
    except scene_view.NoViewerError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"La vue 3D n'a pas pu démarrer : {exc}") from exc
    return {"opened": True}


def _resolver_for(project: str | None):
    """Build a FluxResolver for *project* (or the active one). Pure python, no pxr."""
    name, project_path = _resolve_project(project)
    from features.usd_assembler.resolve.flux_resolver import FluxResolver

    return name, FluxResolver(project_path)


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


class AssemblyCreateRequest(BaseModel):
    name: str
    source: str = ""                # start with the copies of this decor
    project: str | None = None


class AssemblyEditRequest(BaseModel):
    name: str
    ops: list[dict]                 # see decor_edit.edit_decor
    project: str | None = None


def _decor_answer(edit) -> dict:
    """What the page shows of an edit: did the decor change, and what does not fit."""
    from features.usd.reassembly import not_followed

    return {"ok": True, "changed": bool(edit.report.files), "warnings": edit.warnings + not_followed(edit.report, "")}


async def _edit_decor(what: str, edit) -> dict:
    """Run *edit*, which changes a decor, and answer for the page."""
    from flux_usd import UsdFileError

    loop = asyncio.get_running_loop()
    try:
        return _decor_answer(await loop.run_in_executor(None, edit))
    except (ValueError, UsdFileError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        log.exception("%s failed", what)
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/assembly/create")
async def create_usd_assembly(req: AssemblyCreateRequest) -> dict:
    """New decor, empty or with the copies of an existing one."""
    _, project_path = _resolve_project(req.project)
    from features.usd.decor_edit import create_decor

    return await _edit_decor("decor create", lambda: create_decor(project_path, req.name, req.source))


@router.post("/assembly/edit")
async def edit_usd_assembly(req: AssemblyEditRequest) -> dict:
    """Add / remove / duplicate / rename / relink copies of a decor, or pick their variants."""
    _, project_path = _resolve_project(req.project)
    from features.usd.decor_edit import edit_decor

    return await _edit_decor("decor edit", lambda: edit_decor(project_path, req.name, req.ops))


class LayoutPublishRequest(BaseModel):
    name: str
    dcc: str                        # "houdini" | "maya"
    project: str | None = None
    user: str = ""


@router.post("/assembly/layout/publish")
async def publish_usd_assembly_layout(req: LayoutPublishRequest) -> dict:
    """Read where the open software places the copies, publish it as the set dressing, assemble the decor."""
    _, project_path = _resolve_project(req.project)
    dcc = req.dcc.lower()
    if dcc == "houdini":
        from dcc.houdini.houdini_layout import collect_layout
    elif dcc == "maya":
        from dcc.maya.maya_layout import collect_layout
    else:
        raise HTTPException(status_code=400, detail=f"DCC non gere pour le layout : {req.dcc}")
    from features.usd.decor_edit import publish_dressing

    loop = asyncio.get_running_loop()
    collected = await loop.run_in_executor(None, lambda: collect_layout(req.name))
    if not collected.get("ok"):
        raise HTTPException(status_code=503, detail=collected.get("error") or f"{req.dcc} injoignable")
    placements = (collected.get("result") or {}).get("placements") or {}
    version = ""

    def publish():
        nonlocal version
        edit = publish_dressing(project_path, req.name, placements, user=req.user, source=dcc)
        version = edit.version
        return edit

    answer = await _edit_decor("decor layout publish", publish)
    return {**answer, "layout_version": version, "placements": len(placements)}
