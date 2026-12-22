"""FLUX Work (ADR 0051, ADR 0090): versions of a Houdini work scene, for the FLUX Work HDA and the Production menu.

Metadata and the template copy only: Houdini writes the .hip itself (ADR 0005). Mounted at /dcc/houdini/work.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from core import config, paths, tokens_store
from fastapi import APIRouter, HTTPException
from features.houdini_work import api as work_api
from features.production import api as production_store
from flux_runtime.logs import get_logger
from pydantic import BaseModel

T = TypeVar("T")

log = get_logger(__name__)
router = APIRouter()

# Shot steps a FLUX Work can open, in menu order; kept only when the project's step_shot tokens know them.
WORK_TASKS = ("cfx", "fx", "light", "render")


class TaskRef(BaseModel):
    project: str
    seq: str
    shot: str = ""  # empty = sequence task
    task: str


class ReserveRequest(TaskRef):
    author: str = ""
    host: str = ""
    based_on: str = ""
    comment: str = ""
    houdini_version: str = ""
    license: str = ""
    category: str = ""  # Sop | Lop
    ext: str = ""  # scene extension, default from license
    template: bool = False


class CommitRequest(TaskRef):
    version: str
    size: int = 0
    node_types: list[Any] = []
    external_deps: list[Any] = []
    embedded_hdas: list[Any] = []
    render_blocks: list[Any] | None = None  # RENDER: base of the Timeline sync


class RenderPlanRequest(TaskRef):
    base_version: str = ""
    blocks: list[Any] = []  # [{block, shot, range}] of the scene


class RenderApplyRequest(TaskRef):
    push: list[Any] = []
    create: list[Any] = []


class VersionRequest(TaskRef):
    version: str


class LockRequest(TaskRef):
    author: str = ""
    host: str = ""
    force: bool = False


def _project_path(project: str) -> Path:
    path = paths.get_project_path(project)
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")
    return path


def _folder(ref: TaskRef) -> Path:
    try:
        return work_api.work_dir(_project_path(ref.project), ref.seq, ref.shot, ref.task)
    except work_api.WorkError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _author(author: str) -> str:
    return author or config.get_current_user() or ""


async def _run(work: Callable[[], T]) -> T:
    try:
        return await asyncio.get_running_loop().run_in_executor(None, work)
    except work_api.WorkError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/tasks")
async def work_tasks(project: str, category: str = "") -> dict[str, Any]:
    """Departments a FLUX Work can open in this project; *category* (Sop / Lop) keeps
    the ones whose content lives in that network."""
    tokens: dict[str, Any] = tokens_store.load_tokens(_project_path(project)) or {}
    known: list[str] = tokens.get("step_shot") or []
    categories: dict[str, str] = {}
    for task in WORK_TASKS:
        task_category = work_api.TASK_CATEGORY.get(task, "")
        if task in known and (not category or task_category.lower() == category.lower()):
            categories[task] = task_category
    return {"tasks": list(categories), "categories": categories}


def _render_setup(project_path: Path, project: str, seq: str, shot: str) -> dict[str, Any]:
    """What FLUX fills after loading the render template (same steps as the render
    scene): FLUX Sequence, shot blocks, each block's imports and FLUX Render,
    the project resolution."""
    from dcc.houdini.hda.flux_sequence_hda import MODULE_FUNCTIONS  # noqa: PLC0415 - loaded on use
    from features.folder_manager import api as folders  # noqa: PLC0415 - loaded on use

    ranges = work_api.production_ranges(production_store.load_production(project), seq)
    shots: list[dict[str, Any]] = [{"shot": shot.lower()}]
    if not shot:
        shots = folders.sequence_shots(project_path, seq)
    for item in shots:
        rng = ranges.get(str(item.get("shot", "")).lower())
        item["range"] = list(rng) if rng else None
    return {
        "kind": "render_sequence",
        "project": project,
        "seq": seq.lower(),
        "shots": shots,
        "blocks": max(folders.MIN_SHOT_BLOCKS, len(shots)),
        "resolution": folders.render_resolution(project_path),
        "sequence_module": MODULE_FUNCTIONS,
    }


@router.get("/template")
async def work_template(project: str, task: str, seq: str = "", shot: str = "") -> dict[str, Any]:
    """Source of the w000 of a task (the project's template scene, else FLUX's). render
    also gets its setup plan, applied by the Work when it opens w000."""
    project_path = _project_path(project)
    path, source = work_api.template_hip(project_path, task)
    setup = None
    if task.strip() == "render" and seq.strip():
        setup = await asyncio.get_running_loop().run_in_executor(
            None, lambda: _render_setup(project_path, project, seq, shot)
        )
    return {
        "hip": str(path).replace("\\", "/") if path else "",
        "source": source,
        "category": work_api.TASK_CATEGORY.get(task.strip().lower(), ""),
        "setup": setup,
    }


@router.get("/module")
async def work_module() -> dict[str, Any]:
    """PythonModule of the FLUX Work HDA, exec()'d by its bootstrap (no rebuild on fix)."""
    from dcc.houdini.hda.flux_work_hda import module_code  # noqa: PLC0415 - loaded on use

    return {"code": module_code()}


@router.get("/shots")
async def work_shots(project: str) -> dict[str, Any]:
    """Sequences of the Production planning and their shots, for the FLUX Work menus."""
    _project_path(project)
    production = await asyncio.get_running_loop().run_in_executor(
        None, lambda: production_store.load_production(project)
    )
    names: dict[Any, str] = {}
    for sequence in production.get("sequences", []):
        names[sequence.get("id")] = str(sequence.get("name") or "").lower()
    out: dict[str, list[str]] = {name: [] for name in names.values() if name}
    for shot in production.get("shots", []):
        seq = names.get(shot.get("seq_id"))
        name = str(shot.get("name") or "").lower()
        if seq and name:
            out.setdefault(seq, []).append(name)
    return {"sequences": [{"seq": seq, "shots": sorted(shots)} for seq, shots in sorted(out.items())]}


@router.get("/assets")
async def work_assets(project: str) -> dict[str, Any]:
    """Characters of the project, for the Asset menu of the FLUX Work ($ASSET)."""
    from features.folder_manager.api import list_assets  # noqa: PLC0415 - loaded on use

    path = _project_path(project)
    assets = await asyncio.get_running_loop().run_in_executor(None, lambda: list_assets(path, "char"))
    return {"assets": assets}


@router.get("/status")
async def work_status(
    project: str, seq: str, task: str, shot: str = "", based_on: str = "", author: str = "", host: str = ""
) -> dict[str, Any]:
    folder = _folder(TaskRef(project=project, seq=seq, shot=shot, task=task))
    return await _run(lambda: work_api.task_status(folder, based_on=based_on, author=_author(author), host=host))


@router.post("/reserve")
async def work_reserve(req: ReserveRequest) -> dict[str, Any]:
    folder = _folder(req)
    return await _run(
        lambda: work_api.reserve_version(
            folder,
            author=_author(req.author),
            host=req.host,
            based_on=req.based_on,
            comment=req.comment,
            houdini_version=req.houdini_version,
            license=req.license,
            category=req.category,
            project=req.project,
            seq=req.seq,
            shot=req.shot,
            task=req.task,
            ext=req.ext,
            template=req.template,
        )
    )


@router.post("/commit")
async def work_commit(req: CommitRequest) -> dict[str, Any]:
    folder = _folder(req)
    return await _run(
        lambda: work_api.commit_version(
            folder,
            req.version,
            size=req.size,
            node_types=req.node_types,
            external_deps=req.external_deps,
            embedded_hdas=req.embedded_hdas,
            render_blocks=req.render_blocks,
        )
    )


@router.post("/start")
async def work_start(req: LockRequest) -> dict[str, Any]:
    """Scene to open for a task: its newest version, the template copied into w000 when
    the task has none (Houdini then saves w001 at once)."""
    folder = _folder(req)
    project_path = _project_path(req.project)
    return await _run(
        lambda: work_api.start_work(
            folder,
            project_path,
            project=req.project,
            seq=req.seq,
            shot=req.shot,
            task=req.task,
            author=_author(req.author),
            host=req.host,
        )
    )


class LaunchRequest(BaseModel):
    path: str


@router.post("/open")
async def work_open(req: LockRequest) -> dict[str, Any]:
    """Production "Ouvrir le travail Houdini": the task's scene (w000 copied first when
    it has none) sent to a running Houdini, which asks the artist when its scene is not
    blank; no Houdini answering -> a new one on the scene."""
    from dcc.houdini import work_open as wo  # noqa: PLC0415 - loaded on use

    started = await work_start(req)
    res = await asyncio.get_running_loop().run_in_executor(None, lambda: wo.open_in_houdini(started["hip"]))
    return {**res, "version": started["version"], "created_template": started["created_template"]}


@router.post("/launch")
async def work_launch(req: LaunchRequest) -> dict[str, Any]:
    """ "Nouvelle instance" chosen in Houdini: a new Houdini on that work scene. Only a
    FLUX Work version is accepted (never an arbitrary file)."""
    from dcc.houdini import work_open as wo  # noqa: PLC0415 - loaded on use

    if work_api.identify(req.path) is None:
        raise HTTPException(status_code=400, detail=f"Pas une scene FLUX Work : {req.path}")
    return await asyncio.get_running_loop().run_in_executor(None, lambda: wo.launch_work(req.path))


@router.get("/identify")
async def work_identify(path: str) -> dict[str, Any]:
    """Task of an opened scene from its manifest; {"work": None} for a free scene."""
    return {"work": await asyncio.get_running_loop().run_in_executor(None, lambda: work_api.identify(path))}


@router.post("/abort")
async def work_abort(req: VersionRequest) -> dict[str, Any]:
    folder = _folder(req)
    return {"removed": await _run(lambda: work_api.abort_version(folder, req.version))}


@router.post("/lock")
async def work_lock(req: LockRequest) -> dict[str, Any]:
    folder = _folder(req)
    return await _run(lambda: work_api.take_lock(folder, author=_author(req.author), host=req.host, force=req.force))


@router.post("/unlock")
async def work_unlock(req: LockRequest) -> dict[str, Any]:
    folder = _folder(req)
    return {"released": await _run(lambda: work_api.release_lock(folder, author=_author(req.author), host=req.host))}


# ── Autosave and recovery (bricks/flux_houdini_work autosave) ───


class SlotRequest(TaskRef):
    ext: str = ".hip"


@router.get("/autosave/config")
async def autosave_config() -> dict[str, Any]:
    """Interval of this machine (advanced switch, 0 = off) and the local autosave folder."""
    return {"minutes": work_api.autosave_interval_minutes(), "dir": str(work_api.autosave_root()).replace("\\", "/")}


@router.post("/autosave/slot")
async def autosave_slot(req: SlotRequest) -> dict[str, Any]:
    """Local file the next autosave of this work is written to (3 rotating copies)."""

    def _next_slot() -> dict[str, Any]:
        directory = work_api.autosave_dir(work_api.autosave_root(), req.project, req.seq, req.shot, req.task)
        return {"path": str(work_api.next_slot_path(directory, req.ext)).replace("\\", "/")}

    return await _run(_next_slot)


@router.get("/autosave/candidate")
async def autosave_candidate(project: str, seq: str, task: str, shot: str = "") -> dict[str, Any]:
    """Autosave newer than the newest version of the work, to propose at opening."""
    ref = TaskRef(project=project, seq=seq, shot=shot, task=task)
    folder = _folder(ref)
    return {"candidate": await _run(lambda: work_api.autosave_candidate(folder, project, seq, shot, task))}


@router.post("/autosave/recover")
async def autosave_recover(req: LockRequest) -> dict[str, Any]:
    """The newest autosave becomes the next version wNNN+1 (never an overwrite)."""
    folder = _folder(req)
    return await _run(
        lambda: work_api.recover_autosave(
            folder,
            project=req.project,
            seq=req.seq,
            shot=req.shot,
            task=req.task,
            author=_author(req.author),
            host=req.host,
        )
    )


# ── RENDER <-> Production Timeline (bricks/flux_houdini_work render_sync) ─────────


@router.post("/render-sync/plan")
async def render_sync_plan(req: RenderPlanRequest) -> dict[str, Any]:
    """Three-way compare scene / base version / Production for the render Work."""
    folder = _folder(req)
    base_blocks: list[dict[str, Any]] | None = None
    if req.base_version:
        versions: list[dict[str, Any]] = work_api.list_versions(folder)
        manifest = next((version for version in versions if version["version"] == req.base_version), None)
        if manifest is not None and "render_blocks" in manifest:
            base_blocks = manifest.get("render_blocks") or []
    production = await asyncio.get_running_loop().run_in_executor(
        None, lambda: production_store.load_production(req.project)
    )
    return work_api.render_plan(req.blocks, base_blocks, production, req.seq)


@router.post("/render-sync/apply")
async def render_sync_apply(req: RenderApplyRequest) -> dict[str, Any]:
    """Write the pushed ranges / created shots into Production through the normal save
    (stages regenerated, open Houdini notified, folders of new shots created)."""
    from routers.production import ProductionPayload, put_production  # noqa: PLC0415 - loaded on use

    _project_path(req.project)
    production = await asyncio.get_running_loop().run_in_executor(
        None, lambda: production_store.load_production(req.project)
    )
    try:
        done = work_api.render_apply(production, req.seq, req.push, req.create)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if done["updated"] or done["created"]:
        saved = await put_production(req.project, ProductionPayload(production=production))
        done["shot_stages"] = saved.get("shot_stages", [])
    log.info("Render Work -> Production %s %s: %s", req.project, req.seq, done)
    return done
