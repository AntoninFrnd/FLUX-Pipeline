"""Artists of a project and their roles (ADR 0064): read, add or change, remove, claim when none.

The acting user is always the one of the local config, never the request body.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from features.roles import api as roles_api
from pydantic import BaseModel
from utils import project_utils, user_utils

router = APIRouter()


def _ensure_project(project: str) -> None:
    if not project_utils.project_exists(project):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")


class RoleChange(BaseModel):
    user: str
    role: str


@router.get("/{project}")
async def get_roles(project: str) -> dict[str, Any]:
    _ensure_project(project)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: roles_api.summary(project, user_utils.list_users()))


@router.put("/{project}")
async def put_role(project: str, body: RoleChange) -> dict[str, Any]:
    _ensure_project(project)
    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(None, lambda: roles_api.set_role(project, body.user, body.role))
    except roles_api.RoleError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return await loop.run_in_executor(None, lambda: roles_api.summary(project, user_utils.list_users()))


@router.delete("/{project}/{user}")
async def remove_artist(project: str, user: str) -> dict[str, Any]:
    """Take *user* off the project; the account and its files stay."""
    _ensure_project(project)
    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(
            None, lambda: roles_api.remove_from_project(project, user, user_utils.list_users())
        )
    except roles_api.RoleError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return await loop.run_in_executor(None, lambda: roles_api.summary(project, user_utils.list_users()))


@router.post("/{project}/claim")
async def claim(project: str) -> dict[str, Any]:
    _ensure_project(project)
    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(None, lambda: roles_api.claim_supervisor(project))
    except roles_api.RoleError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return await loop.run_in_executor(None, lambda: roles_api.summary(project, user_utils.list_users()))
