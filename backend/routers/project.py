"""Single source of truth for the active project.

The active project is persisted in config.json (last_project) via project_utils,
so it survives a backend restart. The frontend ProjectContext syncs against this.
"""

from __future__ import annotations

from typing import Any

import core  # noqa: F401  # pyright: ignore[reportUnusedImport]  # puts flux_runtime on sys.path
from fastapi import APIRouter, HTTPException
from flux_runtime.logs import get_logger
from pydantic import BaseModel
from utils import project_utils

log = get_logger(__name__)
router = APIRouter()


class ProjectPayload(BaseModel):
    project: str


@router.get("/current")
def get_current_project() -> dict[str, Any]:
    """The active project, None on a fresh workspace or for an artist who is on no project.

    After a change of artist the stored project may be one the new artist is not on: the first of theirs replaces it.
    """
    # Imported here: the router import stays light.
    from features.roles import api as roles_api  # noqa: PLC0415

    current = project_utils.get_current_project()
    if not current or roles_api.is_on_project(current):
        return {"project": current}

    visible = roles_api.visible_projects(project_utils.list_projects())
    first = visible[0] if visible else ""
    project_utils.set_current_project(first)
    return {"project": first or None}


@router.put("/current")
def set_current_project(payload: ProjectPayload) -> dict[str, Any]:
    """Set and persist the active project. 404 if the project does not exist."""
    name = payload.project.strip()
    if not name or not project_utils.project_exists(name):
        raise HTTPException(status_code=404, detail=f"Project not found: {name!r}")
    # Imported here: the router import stays as light as before.
    from features.accounts import api as accounts_api  # noqa: PLC0415
    from features.roles import api as roles_api  # noqa: PLC0415

    refused = accounts_api.sup_entry_refusal(name)
    if refused:
        raise HTTPException(status_code=403, detail=refused)
    if not roles_api.is_on_project(name):
        raise HTTPException(
            status_code=403, detail=f"Tu n'es pas sur le projet {name} : demande à un Lead de t'ajouter."
        )
    project_utils.set_current_project(name)
    # First open by this code: move the root setup files into _flux_setup/, then
    # create/heal project.json. Never blocks.
    try:
        # Imported here: the router stays light, and a failed import only skips this step.
        from core.paths import get_project_path, get_projects_dir  # noqa: PLC0415
        from core.project_setup import migrate_project_setup  # noqa: PLC0415
        from features.folder_manager import api as folders_api  # noqa: PLC0415

        if folders_api.is_direct_project_dir(get_project_path(name), get_projects_dir()):
            migrate_project_setup(get_project_path(name))
            folders_api.ensure_project_config(get_project_path(name))
    except Exception as exc:  # noqa: BLE001
        log.warning("project.json auto-create skipped for %s: %s", name, exc)
    return {"project": name}
