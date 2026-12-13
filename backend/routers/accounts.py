# routers/accounts.py — artist accounts: list, create, profile, password, rename, delete.
# Mounted under /settings next to routers/settings.py (same URLs as before the split,
# bricks step 5); login and the active-artist switch stay in PUT /settings and /settings/init.

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import config
from core.logger import get_logger
from core.paths import set_config_username, set_flux_root
from core.repository_factory import reset_repository, reset_storage
from features.accounts import identity, rename
from utils import user_utils

log = get_logger(__name__)
router = APIRouter()


def _require_role(project: str | None, action: str) -> None:
    """403 unless the active user holds the role *action* needs on *project*."""
    if not project:
        raise HTTPException(status_code=403, detail="Ouvre un projet : cette action dépend de ton rôle.")
    try:
        from features.roles import api as roles_api
        roles_api.require(project, action)
    except ImportError:
        raise HTTPException(status_code=403, detail="Rôles indisponibles.")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


class ProfilesAtRequest(BaseModel):
    path: str


@router.get("/users")
async def list_users() -> dict:
    """Return existing usernames (for first-launch suggestions)."""
    from utils.user_utils import list_users as _list
    loop = asyncio.get_running_loop()
    users = await loop.run_in_executor(None, _list)
    return {"users": users}


@router.get("/users/profiles")
async def list_user_profiles() -> dict:
    """Every artist: first / last name, password set or not, opens freely here (Login, Settings)."""
    from features.roles import api as roles_api

    def _profiles() -> list[dict]:
        is_supervisor = roles_api.identity_is_supervisor()
        return [{**identity.read_profile(u), "free_entry": roles_api.is_free_entry(u, is_supervisor)}
                for u in user_utils.list_users()]

    loop = asyncio.get_running_loop()
    return {"profiles": await loop.run_in_executor(None, _profiles)}


@router.post("/users/profiles-at")
async def list_user_profiles_at(req: ProfilesAtRequest) -> dict:
    """First launch: the artists of the chosen directory, before any account exists here.

    The repository only reads the active root, so an existing team directory becomes the
    root now. Still a first launch without a username, and a new folder is left untouched.
    """

    def _read() -> list[dict]:
        if not config.is_first_launch():
            raise PermissionError
        root = Path(req.path.strip())
        if not req.path.strip() or not (root / "USER").is_dir():
            return []
        set_flux_root(root)
        reset_repository()
        reset_storage()
        return [identity.read_profile(u) for u in user_utils.list_users()]

    loop = asyncio.get_running_loop()
    try:
        return {"profiles": await loop.run_in_executor(None, _read)}
    except PermissionError:
        raise HTTPException(status_code=409, detail="Réservé au premier lancement.")


class NewArtistRequest(BaseModel):
    first_name: str
    last_name: str
    password: str | None = None
    remember: bool = False
    switch: bool = True        # become the active artist right away


@router.post("/users/id-preview")
async def preview_user_id(req: NewArtistRequest) -> dict:
    """Identifier a new artist would get (shown before validation)."""
    loop = asyncio.get_running_loop()
    try:
        user_id = await loop.run_in_executor(
            None, lambda: identity.make_user_id(req.first_name, req.last_name, identity.taken_names()))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"id": user_id}


@router.post("/users")
async def create_artist(req: NewArtistRequest) -> dict:
    """Create an artist from first + last name (optional password), switch to it if asked."""
    from features.accounts import local_identity, passwords

    def _create() -> str:
        user_id = identity.make_user_id(req.first_name, req.last_name, identity.taken_names())
        if req.password:
            passwords.validate_new_password(req.password)
        user_utils.create_user_dir(user_id)
        identity.write_profile(user_id, req.first_name, req.last_name)
        if req.password:
            passwords.set_password(user_id, req.password)
            if req.remember:
                passwords.remember_on_this_pc(user_id)
        if req.switch:
            user_utils.set_current_user(user_id)
            set_config_username(user_id)
            local_identity.set_local_identity(user_id)
        return user_id

    loop = asyncio.get_running_loop()
    try:
        user_id = await loop.run_in_executor(None, _create)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    log.info("Artist created '%s'", user_id)
    return {"id": user_id}


@router.get("/user/profile")
async def get_own_profile() -> dict:
    """Active artist's profile (identifier, first / last name, password set)."""
    user = config.get_current_user()
    if not user:
        raise HTTPException(status_code=400, detail="Aucun utilisateur actif")
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: identity.read_profile(user))


class ProfileUpdate(BaseModel):
    first_name: str = ""
    last_name: str = ""


@router.put("/user/profile")
async def put_own_profile(req: ProfileUpdate) -> dict:
    """Fill or change the active artist's first / last name (identifier unchanged)."""
    user = config.get_current_user()
    if not user:
        raise HTTPException(status_code=400, detail="Aucun utilisateur actif")
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None, lambda: identity.write_profile(user, req.first_name, req.last_name))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


class PasswordChange(BaseModel):
    current: str | None = None   # required when a password is already set
    new: str | None = None       # empty / None removes the password


@router.put("/user/password")
async def put_own_password(req: PasswordChange) -> dict:
    """Set, change or remove the active artist's password."""
    from features.accounts import passwords
    user = config.get_current_user()
    if not user:
        raise HTTPException(status_code=400, detail="Aucun utilisateur actif")

    def _change() -> bool:
        if not passwords.check_password(user, req.current):
            raise PermissionError("Mot de passe actuel incorrect.")
        has = passwords.set_password(user, req.new)
        passwords.forget_on_this_pc(user)
        return has

    loop = asyncio.get_running_loop()
    try:
        has = await loop.run_in_executor(None, _change)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    log.info("Password %s for '%s'", "set" if has else "removed", user)
    return {"has_password": has}


class ProjectScoped(BaseModel):
    project: str | None = None


@router.post("/users/{name}/reset-password")
async def reset_password(name: str, req: ProjectScoped) -> dict:
    """Remove an artist's password: lead or supervisor of the active project only."""
    from features.accounts import passwords
    name = name.strip().upper()
    if not user_utils.user_exists(name):
        raise HTTPException(status_code=404, detail=f"Artiste introuvable : {name}")
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, lambda: _require_role(req.project, "reset_password"))
    try:
        await loop.run_in_executor(None, lambda: passwords.set_password(name, None))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    log.info("Password reset for '%s' by '%s' (project %s)", name, config.get_current_user(), req.project)
    return {"success": True}


class UserRenameRequest(BaseModel):
    old: str
    new: str
    project: str | None = None   # needed to rename ANOTHER artist (supervisor)


@router.put("/users/rename")
async def rename_user_endpoint(req: UserRenameRequest) -> dict:
    """Rename an artist (folder + alias so the history follows; active user follows).

    Your own account is always yours; another artist's needs a lead of the project.
    """
    loop = asyncio.get_running_loop()
    if req.old.strip().upper() != (config.get_current_user() or ""):
        await loop.run_in_executor(None, lambda: _require_role(req.project, "rename_accounts"))
    ok, msg = await loop.run_in_executor(None, lambda: rename.rename_user(req.old, req.new))
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": True, "message": msg}


class UserRenameByNameRequest(BaseModel):
    old: str
    first_name: str
    last_name: str = ""          # empty = the first name alone
    project: str | None = None   # needed to rename ANOTHER artist (lead or supervisor)


@router.post("/users/rename-preview")
async def preview_rename(req: UserRenameByNameRequest) -> dict:
    """Identifier artist *old* would get with this first / last name (ADR 0079)."""
    loop = asyncio.get_running_loop()
    try:
        user_id = await loop.run_in_executor(
            None, lambda: identity.id_for_rename(req.first_name, req.last_name, req.old, identity.taken_names()))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"id": user_id}


@router.put("/users/rename-by-name")
async def rename_user_by_name(req: UserRenameByNameRequest) -> dict:
    """Rename an artist from first + last name: identifier from the initials (ADR 0079),
    folder + alias as /users/rename, display name stored. Same identifier = only the
    display name changes. Another artist's account needs a lead of the project."""
    loop = asyncio.get_running_loop()
    old = req.old.strip().upper()
    if old != (config.get_current_user() or ""):
        await loop.run_in_executor(None, lambda: _require_role(req.project, "rename_accounts"))

    def _rename() -> tuple[str, str]:
        if not user_utils.user_exists(old):
            raise ValueError(f"Artiste introuvable : {old}")
        new_id = identity.id_for_rename(req.first_name, req.last_name, old, identity.taken_names())
        if new_id != old:
            ok, msg = rename.rename_user(old, new_id)
            if not ok:
                raise ValueError(msg)
        else:
            msg = f"Nom de {old} mis à jour"
        identity.write_profile(new_id, req.first_name, req.last_name)
        return new_id, msg

    try:
        new_id, msg = await loop.run_in_executor(None, _rename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return {"success": True, "id": new_id, "message": msg}


@router.delete("/users/{name}")
async def delete_user_endpoint(name: str, project: str | None = None) -> dict:
    """Delete an artist and their data (refuses the active user; supervisor only)."""
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, lambda: _require_role(project, "manage_accounts"))
    ok, msg = await loop.run_in_executor(None, lambda: user_utils.delete_user(name))
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": True, "message": msg}
