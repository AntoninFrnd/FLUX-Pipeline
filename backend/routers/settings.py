"""User preferences, first launch and workspaces. Artist accounts: routers/accounts.py."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from core import config
from core.constants import FLUX_MARKER_FILENAME, FLUX_ROOT_DIRS
from core.paths import (
    add_flux_root,
    ensure_dir,
    get_flux_root,
    get_flux_roots,
    get_project_path,
    remove_flux_root,
    same_root,
    set_config_username,
    set_flux_root,
)
from core.repository_factory import reset_repository, reset_storage
from fastapi import APIRouter, BackgroundTasks, HTTPException
from features.system.api import ensure_manual_in_root
from flux_runtime.logs import get_logger
from pydantic import BaseModel
from utils import user_utils

log = get_logger(__name__)
router = APIRouter()


class InitRequest(BaseModel):
    workspace: str
    username: str = ""  # existing artist picked in the wizard
    first_name: str | None = None  # new artist: identifier built from first + last name
    last_name: str | None = None
    password: str | None = None  # new artist: optional; existing artist: its password
    remember: bool = False  # remember the password on this PC


class SettingsUpdate(BaseModel):
    theme_bg: str | None = None
    theme_surface: str | None = None
    theme_fg: str | None = None
    theme_accent: str | None = None
    last_project: str | None = None
    dcc_path: dict[str, Any] | None = None  # {"Maya": "C:/path/maya.exe", ...}
    username: str | None = None
    workspace: str | None = None  # change the pipe directory
    language: str | None = None  # UI language: "fr" | "en"
    log_colors: dict[str, Any] | None = None  # console log-color overrides {level: color}
    password: str | None = None  # password of the artist switched to, if it has one
    remember: bool = False  # remember that artist on this PC


def _check_can_enter(name: str, password: str | None, remember: bool) -> None:
    """403 when *name* has a password that was not given (and is not remembered here).

    A supervisor of the active project, or someone coming back to his own account, needs
    none: the local identity then stays his. Any other entry makes *name* that identity.
    """
    from features.accounts import api as accounts  # noqa: PLC0415 - loaded on use
    from features.roles import api as roles_api  # noqa: PLC0415 - loaded on use

    if not user_utils.user_exists(name):
        accounts.set_local_identity(name)
        return
    if roles_api.enter_without_password(name):
        return
    if not accounts.can_enter(name, password):
        raise HTTPException(status_code=403, detail="Mot de passe incorrect.")
    if remember and password:
        accounts.remember_on_this_pc(name)
    accounts.set_local_identity(name)


def _refuse_during_sup_entry(project_name: str | None = None) -> None:
    """403 while a supervisor is inside another account, outside the project of that entry."""
    from features.accounts import api as accounts  # noqa: PLC0415 - loaded on use

    refused = accounts.sup_entry_refusal(project_name)
    if refused:
        raise HTTPException(status_code=403, detail=refused)


@router.get("")
async def get_settings() -> dict[str, Any]:
    """Return current settings + first-launch state."""
    loop = asyncio.get_running_loop()
    is_first = await loop.run_in_executor(None, config.is_first_launch)
    root = get_flux_root()
    user = config.get_current_user()
    theme = await loop.run_in_executor(None, config.get_theme)
    last_proj = await loop.run_in_executor(None, config.get_last_project)

    dcc_paths = await loop.run_in_executor(None, lambda: config.get("dcc_paths", {}))
    language = await loop.run_in_executor(None, lambda: config.get("language", "fr"))
    log_colors = await loop.run_in_executor(None, config.get_log_colors)
    from features.accounts import api as accounts  # noqa: PLC0415 - loaded on use

    sup_entry = await loop.run_in_executor(None, accounts.current_sup_entry)

    return {
        "sup_entry": sup_entry,
        "first_launch": is_first,
        "workspace": str(root) if root else None,
        "username": user,
        "theme": theme,
        "last_project": last_proj,
        "dcc_paths": dcc_paths,
        "language": language,
        "log_colors": log_colors,
    }


@router.post("/init")
async def init_first_launch(req: InitRequest) -> dict[str, Any]:
    """First-launch setup: scaffold FLUX root structure, persist workspace + username."""
    # Artist names are always stored/displayed in FULL UPPERCASE (frontend + backend).
    from features.accounts import api as accounts  # noqa: PLC0415 - loaded on use

    def _scaffold() -> str:
        root = Path(req.workspace)
        set_flux_root(root)  # users and aliases live under the chosen root
        accounts.forget_local_identity()
        new_artist = bool(req.first_name or req.last_name)
        if new_artist:
            username = accounts.new_user_id(req.first_name or "", req.last_name or "")
            if req.password:
                accounts.validate_new_password(req.password)
        else:
            username = req.username.strip().upper()
            if not user_utils.is_valid_user_name(username):
                raise ValueError(f"Nom d'artiste invalide : {username}")
            _check_can_enter(username, req.password, req.remember)
        for d in FLUX_ROOT_DIRS:
            ensure_dir(root / d)
        (root / FLUX_MARKER_FILENAME).touch()
        ensure_manual_in_root(root)
        # Bootstrap keys go into config.json (next to exe / %APPDATA%/FluxPipeline/
        # when frozen) because is_first_launch reads that file directly - it must NOT
        # depend on the metadata repository, whose location depends on the workspace.
        # When frozen, config.json and prefs.json are two different files, so writing
        # only to prefs.json (via create_user) would leave the wizard looping forever.
        set_config_username(username)
        config.create_user(username, req.workspace)
        if new_artist:
            accounts.set_local_identity(username)
            accounts.write_profile(username, req.first_name, req.last_name)
            if req.password:
                accounts.set_password(username, req.password)
                if req.remember:
                    accounts.remember_on_this_pc(username)
        return username

    loop = asyncio.get_running_loop()
    try:
        username = await loop.run_in_executor(None, _scaffold)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        log.error("init_first_launch failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"success": True, "workspace": req.workspace, "username": username}


@router.put("")
async def update_settings(req: SettingsUpdate) -> dict[str, Any]:
    """Update one or more settings fields."""
    loop = asyncio.get_running_loop()

    if req.theme_bg or req.theme_surface or req.theme_fg or req.theme_accent:
        current = await loop.run_in_executor(None, config.get_theme)
        await loop.run_in_executor(
            None,
            lambda: config.set_theme(
                req.theme_bg or current["bg"],
                req.theme_surface or current["surface"],
                req.theme_fg or current["fg"],
                req.theme_accent or current["accent"],
            ),
        )

    if req.last_project is not None:
        last_project = req.last_project
        await loop.run_in_executor(None, lambda: _refuse_during_sup_entry(last_project))
        await loop.run_in_executor(None, lambda: config.set_last_project(last_project))

    if req.language:
        lang = req.language if req.language in ("fr", "en") else "fr"
        await loop.run_in_executor(None, lambda: config.set("language", lang))

    if req.log_colors is not None:
        log_colors = req.log_colors
        await loop.run_in_executor(None, lambda: config.set_log_colors(log_colors))

    if req.dcc_path:
        for dcc_name, path in req.dcc_path.items():
            await loop.run_in_executor(None, lambda d=dcc_name, p=path: config.set_dcc_exe(d, p))

    if req.username:
        # Artist names are always stored/displayed in FULL UPPERCASE (frontend + backend).
        new_user = req.username.strip().upper()
        if not user_utils.is_valid_user_name(new_user):
            raise HTTPException(status_code=400, detail=f"Nom d'artiste invalide : {new_user}")
        if new_user != config.get_current_user():
            from features.accounts import api as accounts  # noqa: PLC0415 - loaded on use

            if not user_utils.user_exists(new_user) and accounts.is_retired_name(new_user):
                raise HTTPException(
                    status_code=400, detail=f"{new_user} a appartenu à un autre artiste, choisis un autre nom."
                )
            await loop.run_in_executor(None, lambda: _check_can_enter(new_user, req.password, req.remember))
        # set_current_user also creates the folder FLUX_ROOT/user_spec/<name>/.
        await loop.run_in_executor(None, lambda: user_utils.set_current_user(new_user))
        await loop.run_in_executor(None, lambda: set_config_username(new_user))
        log.info("User switched to '%s'", new_user)

    if req.workspace:
        await loop.run_in_executor(None, _refuse_during_sup_entry)

        workspace = Path(req.workspace)

        def _update_workspace() -> None:
            for d in FLUX_ROOT_DIRS:
                ensure_dir(workspace / d)
            (workspace / FLUX_MARKER_FILENAME).touch(exist_ok=True)
            ensure_manual_in_root(workspace)
            # Forget the previous root's projects and restore this root's own prefs;
            # the cached metadata/storage backends are bound to the old root, drop them.
            old_root = get_flux_root()
            if old_root:
                config.stash_workspace_prefs(str(old_root))
            set_flux_root(workspace)
            reset_repository()
            reset_storage()
            config.set("workspace", str(workspace))
            config.restore_workspace_prefs(str(workspace))

        await loop.run_in_executor(None, _update_workspace)
        log.info("Workspace changed to '%s'", req.workspace)

    return {"success": True}


class WorkspacePath(BaseModel):
    path: str


def _workspaces_payload() -> dict[str, Any]:
    root = get_flux_root()
    active = str(root) if root else None
    workspaces: list[dict[str, Any]] = []
    for path in get_flux_roots():
        is_active = active is not None and same_root(path, active)
        workspaces.append({"path": path, "exists": Path(path).is_dir(), "active": is_active})
    return {"active": active, "workspaces": workspaces}


@router.get("/workspaces")
async def list_workspaces() -> dict[str, Any]:
    """Known FLUX directories on this machine and the active one."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _workspaces_payload)


@router.post("/workspaces")
async def add_workspace(req: WorkspacePath) -> dict[str, Any]:
    """Register a FLUX directory (not activated; activate with PUT /settings)."""
    if not req.path.strip():
        raise HTTPException(status_code=400, detail="Chemin vide")
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, lambda: add_flux_root(req.path.strip()))
    return await loop.run_in_executor(None, _workspaces_payload)


@router.post("/workspaces/remove")
async def remove_workspace(req: WorkspacePath) -> dict[str, Any]:
    """Forget a FLUX directory from the list. Files are kept; the active one is refused."""
    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(None, lambda: remove_flux_root(req.path))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Impossible de retirer le répertoire actif") from exc
    return await loop.run_in_executor(None, _workspaces_payload)


# ── Per-user data blob (favorites / recents / archived, …) ────────────────────


@router.get("/user-data")
async def get_user_data() -> dict[str, Any]:
    """Return the active user's settings blob (user_spec/<user>/UserSettings/User.json)."""
    user = config.get_current_user()
    if not user:
        return {}
    from features.accounts.api import PASSWORD_KEY  # noqa: PLC0415 - loaded on use

    loop = asyncio.get_running_loop()
    data = await loop.run_in_executor(None, lambda: user_utils.read_user_data(user))
    data.pop(PASSWORD_KEY, None)  # the hash never leaves the backend
    return data


@router.put("/user-data")
async def put_user_data(patch: dict[str, Any]) -> dict[str, Any]:
    """Merge *patch* into the active user's settings blob and persist it."""
    user = config.get_current_user()
    if not user:
        raise HTTPException(status_code=400, detail="Aucun utilisateur actif")

    from features.accounts.api import PASSWORD_KEY  # noqa: PLC0415 - loaded on use

    def _merge() -> dict[str, Any]:
        data = user_utils.read_user_data(user)
        # The password only changes through PUT /settings/user/password.
        data.update({k: v for k, v in patch.items() if k != PASSWORD_KEY})
        user_utils.write_user_data(user, data)
        return {k: v for k, v in data.items() if k != PASSWORD_KEY}

    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _merge)


# ── Enabled DCCs per user ────────────────────────────────────────────


class EnabledDccsUpdate(BaseModel):
    enabled: list[str] | None = None  # None = reset (all DCCs enabled)


def _known_dcc_keys() -> set[str]:
    from features.launcher.api import DCC_FRONTEND_KEYS  # noqa: PLC0415 - loaded on use

    return set(DCC_FRONTEND_KEYS)


@router.get("/enabled-dccs")
async def get_enabled_dccs() -> dict[str, Any]:
    """Return {known, enabled}; enabled is None when the user never chose (= all)."""
    user = config.get_current_user()
    known = sorted(_known_dcc_keys())
    if not user:
        return {"known": known, "enabled": None}
    loop = asyncio.get_running_loop()
    enabled = await loop.run_in_executor(None, lambda: user_utils.get_enabled_dccs(user))
    return {"known": known, "enabled": enabled}


@router.put("/enabled-dccs")
async def put_enabled_dccs(req: EnabledDccsUpdate) -> dict[str, Any]:
    """Persist the active user's enabled DCC keys in user_spec/<user>/ (User.json)."""
    user = config.get_current_user()
    if not user:
        raise HTTPException(status_code=400, detail="Aucun utilisateur actif")
    known = _known_dcc_keys()
    loop = asyncio.get_running_loop()
    try:
        enabled = await loop.run_in_executor(None, lambda: user_utils.set_enabled_dccs(user, req.enabled, known))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"known": sorted(known), "enabled": enabled}


# ── Advanced settings ───────────────────────────────────────────────────


class AdvancedProjectUpdate(BaseModel):
    project: str
    values: dict[str, Any]


class AdvancedSwitchesUpdate(BaseModel):
    values: dict[str, Any]  # {name: value, or null to go back to the default}


@router.get("/advanced")
async def get_advanced(project: str | None = None) -> dict[str, Any]:
    """project.json settings of *project* (or the last project) + this machine's publish switches."""
    from features.settings.api import read_project_settings, read_switches  # noqa: PLC0415 - loaded on use

    loop = asyncio.get_running_loop()
    name = project or config.get_last_project()
    proj = None
    if name and get_project_path(name).exists():
        proj = await loop.run_in_executor(None, lambda: read_project_settings(get_project_path(name)))
        proj["name"] = name
    return {"project": proj, "switches": await loop.run_in_executor(None, read_switches)}


@router.put("/advanced/project")
async def put_advanced_project(req: AdvancedProjectUpdate, background: BackgroundTasks) -> dict[str, Any]:
    """Write the project.json settings (validated; nothing written on error)."""
    from features.settings.api import write_project_settings  # noqa: PLC0415 - loaded on use
    from features.usd.api import assembly_settings, refresh_project  # noqa: PLC0415 - loaded on use

    project_path = get_project_path(req.project)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {req.project}")
    loop = asyncio.get_running_loop()
    previous = await loop.run_in_executor(None, lambda: assembly_settings(project_path))
    try:
        res = await loop.run_in_executor(None, lambda: write_project_settings(project_path, req.values))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    background.add_task(refresh_project, project_path, previous)
    res["name"] = req.project
    return res


@router.post("/advanced/project/{project}/kit")
def post_project_kit(project: str) -> dict[str, str]:
    """Write in the project what it needs to go on without FLUX, or bring it up to date."""
    from features.roles import api as roles  # noqa: PLC0415 - loaded on use
    from features.shelf_manager.api import HDA_STAGING_DIR  # noqa: PLC0415 - loaded on use
    from features.usd.api import write_project_kit  # noqa: PLC0415 - loaded on use

    project_path = get_project_path(project)
    if not project_path.is_dir():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")
    try:
        roles.require(project, "edit_entity")
        return {"folder": str(write_project_kit(project_path, HDA_STAGING_DIR))}
    except roles.RoleError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Kit non écrit : {exc}") from exc


@router.put("/advanced/switches")
async def put_advanced_switches(req: AdvancedSwitchesUpdate) -> dict[str, Any]:
    """Save and apply the publish switches of this machine."""
    from features.settings.api import save_switches  # noqa: PLC0415 - loaded on use

    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, lambda: save_switches(req.values))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
