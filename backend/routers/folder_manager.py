"""Folder manager routes: projects, assets, sequences and shots, items on disk, presets and Houdini backups."""

from __future__ import annotations

import asyncio
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar, cast

from core.paths import (
    force_remove,
    force_rmtree,
    get_flux_root,
    get_project_path,
    get_projects_dir,
    is_subpath,
    move_whole,
)
from core.publish_store.publish_layout import holds_publish
from core.tokens_store import load_tokens
from fastapi import APIRouter, BackgroundTasks, HTTPException
from features.folder_manager.api import (
    PROJECT_SCHEMA,
    TaskFolderRequest,
    create_asset,
    create_project,
    create_sequence,
    create_shot,
    create_task_folder,
    ensure_project_config,
    find_task_folder,
    heal_tokens_from_disk,
    is_direct_project_dir,
    is_locked,
    list_projects,
    list_shots,
    load_locks,
    project_exists,
    read_work_profiles,
    relative_path,
    set_lock,
    with_setup,
    write_project_settings,
    write_work_profiles,
)
from features.folder_manager.api import preset_library as preset_manager
from features.production.api import archive_folder
from flux_naming import layout
from flux_naming.constants import EP_PADDING, RESERVED_DIRS, RESERVED_TASK_DIRS, SEQ_PADDING, SHOT_PADDING
from flux_naming.naming import is_token_folder
from flux_naming.tokens import ep_of_seq, names_of_type, type_of_name
from flux_runtime.logs import get_logger
from pydantic import BaseModel

log = get_logger(__name__)
router = APIRouter()

_NUM_RE = re.compile(r"\d+")
T = TypeVar("T")


def _parse_int(label: str) -> int:
    """Extract integer from label like '010' → 10, '10' → 10."""
    m = _NUM_RE.search(label)
    if not m:
        raise ValueError(f"Impossible d'extraire un numéro depuis '{label}'")
    return int(m.group())


# ── Projects ──────────────────────────────────────────────────────────────────


class ProjectCreate(BaseModel):
    name: str
    painter_presets: list[str] | None = None  # Painter export presets of the project


@router.get("/projects/{project_name}/relative-path")
async def get_relative_path(project_name: str, rel_path: str = "") -> dict[str, Any]:
    """Houdini path of a project item on the FLUX Work scene variables (Copy Path Relative)."""
    project_path = get_project_path(project_name)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")
    path = await asyncio.get_running_loop().run_in_executor(
        None, lambda: relative_path(project_path, project_name, rel_path)
    )
    return {"path": path}


@router.get("/projects/{project_name}/tokens")
async def get_project_tokens(project_name: str) -> dict[str, Any]:
    project_path = get_project_path(project_name)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")
    loop = asyncio.get_running_loop()
    # Auto-heal first: adopt on-disk assets/shots that have no token yet so the
    # composer's name/seq/shot pickers list everything that exists on disk. Idempotent
    # and non-destructive; a scan hiccup must never block returning the tokens.
    try:
        await loop.run_in_executor(None, lambda: heal_tokens_from_disk(project_path))
    except Exception as exc:  # noqa: BLE001 — heal is best-effort, never fatal
        log.warning("Token auto-heal skipped for %s: %s", project_name, exc)
    # project.json auto-creation at first open; best-effort, never blocks.
    try:
        if is_direct_project_dir(project_path, get_projects_dir()):
            await loop.run_in_executor(None, lambda: ensure_project_config(project_path))
    except Exception as exc:  # noqa: BLE001
        log.warning("project.json auto-create skipped for %s: %s", project_name, exc)
    tokens = await loop.run_in_executor(None, lambda: load_tokens(project_path))
    return {"tokens": tokens}


@router.get("/projects/{project_name}/config")
async def get_project_config(project_name: str) -> dict[str, Any]:
    """Return <project>/project.json (created or healed first) and what its settings window needs."""
    from features.launcher.api import installed_versions  # noqa: PLC0415 - loaded on use

    project_path = get_project_path(project_name)
    if not is_direct_project_dir(project_path, get_projects_dir()):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")
    loop = asyncio.get_running_loop()
    config, warnings = await loop.run_in_executor(None, lambda: ensure_project_config(project_path))
    installed = await loop.run_in_executor(None, installed_versions)
    return {"config": config, "warnings": warnings, "schema": PROJECT_SCHEMA, "installed_versions": installed}


class ProjectSettingsPayload(BaseModel):
    settings: dict[str, Any]


@router.put("/projects/{project_name}/config")
async def put_project_config(
    project_name: str, payload: ProjectSettingsPayload, background: BackgroundTasks
) -> dict[str, Any]:
    """Merge advanced settings into project.json (identity keys are kept)."""
    from features.usd.api import assembly_settings, refresh_project  # noqa: PLC0415 - loaded on use

    project_path = get_project_path(project_name)
    if not is_direct_project_dir(project_path, get_projects_dir()):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")
    _require_role(project_name, "project_settings")
    loop = asyncio.get_running_loop()
    previous = await loop.run_in_executor(None, lambda: assembly_settings(project_path))
    try:
        config = await loop.run_in_executor(None, lambda: write_project_settings(project_path, payload.settings))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    background.add_task(refresh_project, project_path, previous)
    return {"config": config}


class WorkProfilesPayload(BaseModel):
    profiles: list[dict[str, Any]]


@router.get("/projects/{project_name}/work-profiles")
async def get_work_profiles(project_name: str) -> dict[str, Any]:
    """Work profiles the project shares with its artists (project.json "ui")."""
    project_path = get_project_path(project_name)
    if not is_direct_project_dir(project_path, get_projects_dir()):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")
    loop = asyncio.get_running_loop()
    return {"profiles": await loop.run_in_executor(None, lambda: read_work_profiles(project_path))}


@router.put("/projects/{project_name}/work-profiles")
async def put_work_profiles(project_name: str, payload: WorkProfilesPayload) -> dict[str, Any]:
    project_path = get_project_path(project_name)
    if not is_direct_project_dir(project_path, get_projects_dir()):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")
    _require_role(project_name, "project_settings")
    loop = asyncio.get_running_loop()
    try:
        profiles = await loop.run_in_executor(None, lambda: write_work_profiles(project_path, payload.profiles))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"profiles": profiles}


@router.get("/projects")
async def get_projects() -> dict[str, Any]:
    """The projects the active user is on; 503 while the shared folder cannot be reached."""
    from features.roles import api as roles_api  # noqa: PLC0415 - loaded on use

    loop = asyncio.get_running_loop()
    root = get_flux_root()
    if root and not await loop.run_in_executor(None, root.is_dir):
        raise HTTPException(status_code=503, detail=f"Dossier FLUX injoignable : {root}")

    projects = await loop.run_in_executor(None, lambda: roles_api.visible_projects(list_projects()))
    return {"projects": projects}


@router.post("/projects")
async def post_project(req: ProjectCreate) -> dict[str, Any]:
    from features.accounts.api import sup_entry_refusal  # noqa: PLC0415 - loaded on use

    refused = sup_entry_refusal()
    if refused:
        raise HTTPException(status_code=403, detail=refused)
    if project_exists(req.name):
        raise HTTPException(status_code=409, detail=f"Projet '{req.name}' existe déjà")
    loop = asyncio.get_running_loop()
    try:
        path = await loop.run_in_executor(None, lambda: create_project(req.name, painter_presets=req.painter_presets))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    from core import config  # noqa: PLC0415 - loaded on use
    from features.roles import api as roles_api  # noqa: PLC0415 - loaded on use
    from features.shelf_manager.api import HDA_STAGING_DIR  # noqa: PLC0415 - loaded on use
    from features.usd.api import write_project_kit  # noqa: PLC0415 - loaded on use

    # The creator is the project's supervisor.
    try:
        await loop.run_in_executor(None, lambda: roles_api.init_project_roles(path.name, config.get_current_user()))
    except OSError as e:
        log.warning("roles.json not written for %s: %s", path.name, e)
    # The project works without it, and the settings can write it again.
    try:
        await loop.run_in_executor(None, lambda: write_project_kit(path, HDA_STAGING_DIR))
    except OSError as e:
        log.warning("kit not written for %s: %s", path.name, e)
    # The folder name is the formatted token (e.g. "my proj" -> "MY_PROJ").
    return {"name": path.name, "path": str(path)}


def _require_role(project: str, action: str) -> None:
    """403 when the active user's project role is too low."""
    from features.roles import api as roles_api  # noqa: PLC0415 - loaded on use

    try:
        roles_api.require(project, action)
    except roles_api.RoleError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.delete("/projects/{project_name}")
async def delete_project(project_name: str) -> dict[str, Any]:
    """Hard-delete a whole project folder from the workspace.

    Deliberately destructive: the frontend only calls this after the user typed the
    exact confirmation phrase in the Archives view. Guarded so it can only ever remove
    a direct child of DOSSIER_PROJETS — never a traversal target, never the dir itself.
    """
    name = project_name.strip()
    if not name or not project_exists(name):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {name}")
    _require_role(name, "delete_project")

    projects_dir = get_projects_dir().resolve()
    project_path = get_project_path(name).resolve()

    # Must be a direct child of the projects dir (blocks '..', absolute names, symlink escapes).
    if project_path.parent != projects_dir or not is_subpath(project_path, projects_dir):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")

    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(None, lambda: force_rmtree(project_path))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    # If the deleted project was the active one, clear it so the app falls back cleanly.
    from utils import project_utils  # noqa: PLC0415 - loaded on use

    if project_utils.get_current_project() == name:
        project_utils.set_current_project("")

    log.warning("Hard-deleted project %s", project_path)
    return {"deleted": name}


# ── Assets ────────────────────────────────────────────────────────────────────
# assets/{type}/{name}/{step}/{task}/{variant}/{version}; tokens.json holds
# value lists only, every path comes from flux_naming.layout.


class AssetCreate(BaseModel):
    project: str
    type: str
    name: str


def _subdirs(folder: Path) -> list[Path]:
    try:
        return [p for p in folder.iterdir() if p.is_dir()]
    except OSError:
        return []


@router.get("/suggest")
async def suggest_tokens(
    project: str,
    field: str,  # 'name' | 'step' | 'task' | 'variant'
    mode: str = "asset",
    type: str = "",
    name: str = "",
    step: str = "",
    task: str = "",
    seq: str = "",
    shot: str = "",
) -> dict[str, Any]:
    """Contextual suggestions, scanned from the folders on disk (see flux_naming.layout).

    Never returns a global list: always scoped to the current selection.
    """
    project_path = _require_project(project)

    def _work() -> list[str]:
        tokens = load_tokens(project_path)
        if mode == "asset":
            if field == "name":
                return names_of_type(tokens, type) if type else []
            typ = type or type_of_name(tokens, name) or ""
            if not typ or not name:
                return []
            root = layout.asset_root(project_path, typ, name)
        else:
            if not seq or not shot:
                return []
            root = layout.shot_root(project_path, seq, shot, ep_of_seq(tokens, seq))
        folder = {
            "step": root,
            "task": root / step if step else None,
            "variant": root / step / task if step and task else None,
        }.get(field)
        if folder is None:
            return []
        reserved = RESERVED_DIRS if field == "step" else RESERVED_TASK_DIRS
        return sorted(d.name for d in _subdirs(folder) if is_token_folder(d.name, reserved))

    loop = asyncio.get_running_loop()
    return {"suggestions": await loop.run_in_executor(None, _work)}


@router.post("/assets")
async def post_asset(req: AssetCreate) -> dict[str, Any]:
    project_path = _require_project(req.project)
    loop = asyncio.get_running_loop()
    try:
        path = await loop.run_in_executor(None, lambda: create_asset(project_path, req.type, req.name))
    except (ValueError, FileExistsError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"name": path.name, "type": path.parent.name, "path": str(path)}


# ── Sequences & Shots ─────────────────────────────────────────────────────────


class SequenceCreate(BaseModel):
    project: str
    seq_number: int  # 10 -> "010" (SEQ_PADDING)
    ep: int | str | None = None  # optional episode: shots/{ep}/{seq}


class ShotCreate(BaseModel):
    project: str
    seq_number: int
    shot_number: int  # 20 -> "0020" (SHOT_PADDING)
    ep: int | str | None = None


@router.get("/projects/{project_name}/sequences")
async def get_sequences(project_name: str) -> dict[str, Any]:
    project_path = _require_project(project_name)
    loop = asyncio.get_running_loop()
    tokens = await loop.run_in_executor(None, lambda: load_tokens(project_path))
    seqs = sorted(tokens.get("seq") or {})
    # padding: digits of NEW labels, so the UI pads like the backend creates.
    return {
        "sequences": seqs,
        "episodes": {s: ep_of_seq(tokens, s) for s in seqs},
        "padding": {"ep": EP_PADDING, "seq": SEQ_PADDING, "shot": SHOT_PADDING},
    }


@router.post("/sequences")
async def post_sequence(req: SequenceCreate) -> dict[str, Any]:
    project_path = _require_project(req.project)
    loop = asyncio.get_running_loop()
    try:
        path = await loop.run_in_executor(None, lambda: create_sequence(project_path, req.seq_number, ep=req.ep))
    except (ValueError, FileExistsError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"seq": path.name, "path": str(path)}


@router.get("/projects/{project_name}/sequences/{seq_label}/shots")
async def get_shots(project_name: str, seq_label: str) -> dict[str, Any]:
    """seq_label is the seq value ('010') or its number ('10')."""
    project_path = _require_project(project_name)
    try:
        seq_number = _parse_int(seq_label)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    loop = asyncio.get_running_loop()
    shots = await loop.run_in_executor(None, lambda: list_shots(project_path, seq_number))
    return {"shots": shots}  # ["010/0020", ...] ("seq/shot" keys)


@router.post("/shots")
async def post_shot(req: ShotCreate) -> dict[str, Any]:
    project_path = _require_project(req.project)
    loop = asyncio.get_running_loop()
    try:
        path = await loop.run_in_executor(
            None, lambda: create_shot(project_path, req.seq_number, req.shot_number, ep=req.ep)
        )
    except (ValueError, FileExistsError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"seq": path.parent.name, "shot": path.name, "path": str(path)}


# ── Folders made by hand ──────────────────────────────────────────────────────


class TaskFolderCreate(BaseModel):
    """An asset (type, name) or a shot (seq, shot), a step, then a task or the software of a work folder."""

    project: str
    step: str
    task: str = ""
    variant: str = ""
    software: str = ""
    type: str = ""
    name: str = ""
    seq: str = ""
    shot: str = ""
    preview: bool = False  # only answer the path, create nothing


@router.post("/task-folder")
async def post_task_folder(req: TaskFolderCreate) -> dict[str, Any]:
    """Create a step / task folder by hand, or tell where it would go."""
    project_path = _require_project(req.project)
    request = TaskFolderRequest(**req.model_dump(exclude={"project", "preview"}))
    make = find_task_folder if req.preview else create_task_folder
    try:
        folder = await asyncio.get_running_loop().run_in_executor(None, lambda: make(project_path, request))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"rel_path": layout.rel_posix(project_path, folder.path), "step": folder.step, "exists": folder.exists}


# ── Rename / Move ─────────────────────────────────────────────────────────────


_PUBLISHED_STAYS = (
    "contient des publishs : le renommer ou le déplacer casserait les scènes et les USD qui les utilisent. "
    "Crée le nouveau dossier et republie dedans."
)


class ItemPatch(BaseModel):
    project: str
    subpath: str  # current parent, relative from project root
    name: str  # current item name
    new_name: str = ""  # desired new name  (empty = keep)
    new_subpath: str | None = None  # desired new parent: "" = project root, None = keep


@router.patch("/items")
async def patch_item(req: ItemPatch) -> dict[str, Any]:
    project_path = get_project_path(req.project)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {req.project}")

    src_path = (project_path / req.subpath / req.name) if req.subpath else (project_path / req.name)
    # The source must stay inside the project, like the destination.
    if not is_subpath(src_path.resolve().parent, project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")
    if not src_path.exists():
        raise HTTPException(status_code=404, detail=f"Introuvable : {req.name}")

    new_name = req.new_name.strip() or req.name
    new_subpath = req.subpath if req.new_subpath is None else req.new_subpath.strip()
    dst_path = (project_path / new_subpath / new_name) if new_subpath else (project_path / new_name)

    # A locked item cannot be MOVED (parent change). Pure rename stays allowed.
    # Only the item itself is checked — a locked child never blocks its parent.
    rel_src = f"{req.subpath}/{req.name}" if req.subpath else req.name
    if new_subpath != req.subpath and is_locked(project_path, rel_src):
        raise HTTPException(status_code=423, detail=f"Élément verrouillé : {req.name}")

    if src_path.resolve() == dst_path.resolve():
        raise HTTPException(status_code=400, detail="Source et destination identiques")

    if not is_subpath(dst_path.resolve().parent, project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")

    if src_path.is_dir():
        try:
            dst_path.resolve().relative_to(src_path.resolve())
            raise HTTPException(status_code=400, detail="Impossible de déplacer un dossier dans lui-même")
        except ValueError:
            pass

    if dst_path.exists():
        raise HTTPException(status_code=409, detail=f"'{new_name}' existe déjà à destination")

    # What leaves the ARCHIVE is a restore: always allowed.
    loop = asyncio.get_running_loop()
    if not _is_archived(project_path, src_path):
        published = await loop.run_in_executor(None, lambda: holds_publish(project_path, rel_src))
        if published:
            raise HTTPException(status_code=409, detail=f"{req.name} {_PUBLISHED_STAYS}")

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        await loop.run_in_executor(None, lambda: move_whole(src_path, dst_path))
    except PermissionError as exc:
        raise HTTPException(status_code=423, detail=str(exc)) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    log.info("Moved/renamed %s → %s", src_path, dst_path)
    return {"name": new_name, "path": str(dst_path)}


# ── Locks ─────────────────────────────────────────────────────────────────────


class LockSet(BaseModel):
    project: str
    subpath: str  # parent relative path; "" = project root
    name: str
    locked: bool


@router.get("/projects/{project_name}/locks")
async def get_locks(project_name: str) -> dict[str, Any]:
    project_path = get_project_path(project_name)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")
    loop = asyncio.get_running_loop()
    locked = await loop.run_in_executor(None, lambda: load_locks(project_path))
    return {"locked": with_setup(locked)}


@router.post("/locks")
async def post_lock(req: LockSet) -> dict[str, Any]:
    project_path = get_project_path(req.project)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {req.project}")
    rel = f"{req.subpath}/{req.name}" if req.subpath else req.name
    loop = asyncio.get_running_loop()
    locked = await loop.run_in_executor(None, lambda: set_lock(project_path, rel, req.locked))
    return {"locked": with_setup(locked)}


# ── Copy ──────────────────────────────────────────────────────────────────────


class ItemCopy(BaseModel):
    project: str
    subpath: str  # source parent, relative from project root
    name: str  # source item name
    dst_subpath: str = ""  # destination parent (relative); "" = project root
    new_name: str = ""  # optional target name (for conflict resolution)


@router.post("/copy")
async def copy_item(req: ItemCopy) -> dict[str, Any]:
    """Copy a file or folder (recursively) to another location inside the same project."""
    project_path = get_project_path(req.project)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {req.project}")

    src_path = (project_path / req.subpath / req.name) if req.subpath else (project_path / req.name)
    # The source must stay inside the project, like the destination.
    if not is_subpath(src_path.resolve().parent, project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")
    if not src_path.exists():
        raise HTTPException(status_code=404, detail=f"Introuvable : {req.name}")

    dst_name = req.new_name.strip() or req.name
    dst_parent = (project_path / req.dst_subpath) if req.dst_subpath else project_path
    dst_path = dst_parent / dst_name

    if not is_subpath(dst_path.resolve().parent, project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")

    if src_path.is_dir():
        try:
            dst_path.resolve().relative_to(src_path.resolve())
            raise HTTPException(status_code=400, detail="Impossible de copier un dossier dans lui-même")
        except ValueError:
            pass

    if dst_path.exists():
        raise HTTPException(status_code=409, detail=f"'{dst_name}' existe déjà à destination")

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    loop = asyncio.get_running_loop()
    try:
        if src_path.is_dir():
            await loop.run_in_executor(None, lambda: shutil.copytree(src_path, dst_path))
        else:
            await loop.run_in_executor(None, lambda: shutil.copy2(src_path, dst_path))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=f"Permission refusée : {dst_name}") from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    log.info("Copied %s → %s", src_path, dst_path)
    return {"name": dst_name, "path": str(dst_path)}


class ItemBringIn(BaseModel):
    project: str
    source: str  # absolute path on the computer
    dst_subpath: str = ""  # destination folder (relative); "" = project root


@router.post("/bring-in")
def bring_in_item(req: ItemBringIn) -> dict[str, str]:
    """Copy a file or folder dropped from the computer into a folder of the project."""
    project_path = get_project_path(req.project)
    folder = project_path / req.dst_subpath
    if not is_subpath(folder.resolve(), project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")

    source = Path(req.source)
    if not source.is_absolute() or not source.exists():
        raise HTTPException(status_code=404, detail=f"Introuvable : {req.source}")
    if not folder.is_dir():
        raise HTTPException(status_code=404, detail=f"Dossier introuvable : {req.dst_subpath}")
    if source.is_dir() and is_subpath(folder.resolve(), source.resolve()):
        raise HTTPException(status_code=400, detail="Impossible de copier un dossier dans lui-même")

    target = _free_path(folder / source.name)
    try:
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Copie impossible : {source.name} ({exc})") from exc

    log.info("Brought in %s → %s", source, target)
    return {"name": target.name, "path": str(target)}


def _free_path(path: Path) -> Path:
    """The path itself, or "name (2).ext" and so on when it is taken."""
    candidate = path
    number = 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        number += 1
    return candidate


# ── Presets (template library) ──────────────────────────────────────


class PresetAdd(BaseModel):
    name: str = ""


class PresetLink(BaseModel):
    src_path: str  # absolute source file path (chosen via the OS file picker)


class PresetRename(BaseModel):
    name: str


class PresetDrop(BaseModel):
    dest_subpath: str = ""  # folder (relative from project root) to drop into; "" = root


class PresetMeta(BaseModel):
    task: str = ""  # TASK token (or DEFAULT); "" clears
    soft: str = ""  # target software key (maya, houdini…); "" clears


class PresetLaunch(BaseModel):
    dcc: str  # frontend software key to launch the linked scene with
    version: str | None = None  # for this launch only, instead of the project's one


def _require_project(project_name: str) -> Path:
    project_path = get_project_path(project_name)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")
    return project_path


def _preset_or_400(result: dict[str, Any]) -> dict[str, Any]:
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "preset operation failed"))
    return result


@router.get("/projects/{project_name}/presets")
async def get_presets(project_name: str) -> dict[str, Any]:
    """The project's presets."""
    project_path = _require_project(project_name)
    loop = asyncio.get_running_loop()
    presets = await loop.run_in_executor(None, lambda: preset_manager.list_presets(project_path))
    return {"presets": presets}


@router.post("/projects/{project_name}/presets")
async def post_preset(project_name: str, req: PresetAdd) -> dict[str, Any]:
    project_path = _require_project(project_name)
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, lambda: preset_manager.add_preset_slot(project_path, req.name))
    return _preset_or_400(res)


@router.put("/projects/{project_name}/presets/{preset_id}/link")
async def put_preset_link(project_name: str, preset_id: str, req: PresetLink) -> dict[str, Any]:
    project_path = _require_project(project_name)
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(
        None, lambda: preset_manager.link_preset(project_path, preset_id, Path(req.src_path))
    )
    return _preset_or_400(res)


@router.put("/projects/{project_name}/presets/{preset_id}/unlink")
async def put_preset_unlink(project_name: str, preset_id: str) -> dict[str, Any]:
    project_path = _require_project(project_name)
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, lambda: preset_manager.unlink_preset(project_path, preset_id))
    return _preset_or_400(res)


@router.put("/projects/{project_name}/presets/{preset_id}/rename")
async def put_preset_rename(project_name: str, preset_id: str, req: PresetRename) -> dict[str, Any]:
    project_path = _require_project(project_name)
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, lambda: preset_manager.rename_preset(project_path, preset_id, req.name))
    return _preset_or_400(res)


@router.delete("/projects/{project_name}/presets/{preset_id}")
async def delete_preset(project_name: str, preset_id: str) -> dict[str, Any]:
    project_path = _require_project(project_name)
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, lambda: preset_manager.remove_preset_slot(project_path, preset_id))
    return _preset_or_400(res)


@router.post("/projects/{project_name}/presets/{preset_id}/drop")
async def post_preset_drop(project_name: str, preset_id: str, req: PresetDrop) -> dict[str, Any]:
    project_path = _require_project(project_name)
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(
        None, lambda: preset_manager.drop_preset(project_path, preset_id, req.dest_subpath)
    )
    return _preset_or_400(res)


@router.put("/projects/{project_name}/presets/{preset_id}/meta")
async def put_preset_meta(project_name: str, preset_id: str, req: PresetMeta) -> dict[str, Any]:
    project_path = _require_project(project_name)
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(
        None, lambda: preset_manager.set_preset_meta(project_path, preset_id, req.task, req.soft)
    )
    return _preset_or_400(res)


@router.post("/projects/{project_name}/presets/{preset_id}/launch")
async def post_preset_launch(project_name: str, preset_id: str, req: PresetLaunch) -> dict[str, Any]:
    """Launch *req.dcc* on a throwaway copy of the preset's scene ("New Scene").

    The preset template is copied to a temp dir first so opening it is non-destructive
    — saving over the New Scene can never corrupt the shared template.
    """
    from features.launcher.api import VersionNotInstalledError, launch_dcc  # noqa: PLC0415 - loaded on use

    project_path = _require_project(project_name)
    loop = asyncio.get_running_loop()
    prep = await loop.run_in_executor(None, lambda: preset_manager.prepare_new_scene(project_path, preset_id))
    if not prep.get("ok"):
        raise HTTPException(status_code=400, detail=prep.get("error", "preset introuvable"))
    scene = cast("str", prep["path"])
    try:
        ok = await loop.run_in_executor(None, lambda: launch_dcc(req.dcc, scene, req.version))
    except VersionNotInstalledError as exc:
        return {
            "ok": False,
            "launched": False,
            "dcc": req.dcc,
            "scene": scene,
            "missing_version": exc.version,
            "installed": exc.installed,
        }
    return {"ok": ok, "launched": ok, "dcc": req.dcc, "scene": scene}


# ── Delete ────────────────────────────────────────────────────────────────────


class ItemDelete(BaseModel):
    project: str
    subpath: str  # relative path from project root, NOT including item name; "" = project root
    name: str


def _is_archived(project_path: Path, item_path: Path) -> bool:
    """True for the ARCHIVE folder of the project and what is in it, whatever the case or the '..' typed."""
    parts = item_path.resolve().relative_to(project_path.resolve()).parts
    return bool(parts) and parts[0].upper() == "ARCHIVE"


@router.delete("/items")
async def delete_item(req: ItemDelete) -> dict[str, Any]:
    """Move an item to the project ARCHIVE; an item already in the ARCHIVE is deleted for good."""
    project_path = get_project_path(req.project)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {req.project}")

    item_path = (project_path / req.subpath / req.name) if req.subpath else (project_path / req.name)

    if not is_subpath(item_path.resolve(), project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")
    # Emptying the archives is permanent: lead or supervisor.
    archived = _is_archived(project_path, item_path)
    if archived:
        _require_role(req.project, "hard_delete")

    if not item_path.exists():
        raise HTTPException(status_code=404, detail=f"Introuvable : {req.name}")

    rel = f"{req.subpath}/{req.name}" if req.subpath else req.name
    if is_locked(project_path, rel):
        raise HTTPException(status_code=423, detail=f"Élément verrouillé : {req.name}")

    loop = asyncio.get_running_loop()
    archived_as = None  # where Ctrl+Z finds it again
    try:
        if archived:
            # force_remove clears read-only bits first: archived publishes are often
            # read-only, so a plain rmtree/unlink fails with WinError 5 on Windows.
            await loop.run_in_executor(None, lambda: force_remove(item_path))
        else:
            archived_as = await loop.run_in_executor(None, lambda: archive_folder(project_path, rel))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    log.info("%s %s", "Deleted" if archived else "Archived", item_path)
    return {"deleted": req.name, "archived_as": archived_as}


# ── Houdini backups cleaning (Disque page) ─────────────────────────


async def _cleanup_call(work: Callable[[], T]) -> T:
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, work)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class HoudiniBackupsApply(BaseModel):
    ids: list[str]  # item ids of the scan (final deletion)


@router.get("/projects/{project_name}/cleanup/houdini-backups")
async def get_houdini_backups(project_name: str) -> dict[str, Any]:
    """Houdini backups / autosave copies older than the setting."""
    from features.work import api as work_api  # noqa: PLC0415 - loaded on use

    project_path = _require_project(project_name)
    return await _cleanup_call(lambda: work_api.scan_backups(project_path, project_name))


@router.post("/projects/{project_name}/cleanup/houdini-backups")
async def post_houdini_backups(project_name: str, req: HoudiniBackupsApply) -> dict[str, Any]:
    """Delete the validated backups that a fresh scan still lists, journal written."""
    from features.work import api as work_api  # noqa: PLC0415 - loaded on use

    project_path = _require_project(project_name)
    return await _cleanup_call(lambda: work_api.delete_backups(project_path, project_name, req.ids))
