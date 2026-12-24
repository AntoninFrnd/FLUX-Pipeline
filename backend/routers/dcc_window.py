"""/dcc-window: what the FLUX window of Maya and Houdini shows.

GET /dcc-window/{project}/files?software=&type=&name=        an asset
GET /dcc-window/{project}/files?software=&ep=&seq=&shot=     a shot
    -> {"assembled": path or "", "products": [{"step", "task", "variant", "element", "formats"}]}
Only the files that the software can import, with their paths in the project.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException
from features.importer import api as importer_api
from utils.project_utils import get_project_path, project_exists

router = APIRouter()

_USD = (".usd", ".usda", ".usdc", ".usdz")
_IMPORTABLE = {
    "maya": (*_USD, ".ma", ".mb", ".abc", ".fbx", ".obj"),
    "houdini": (*_USD, ".bgeo.sc", ".bgeo", ".abc", ".fbx", ".obj", ".vdb"),
}


# Not async: FastAPI then runs it in a thread, the disk may be slow.
@router.get("/{project}/files")
def read_files(
    project: str, software: str, type: str = "", name: str = "", ep: str = "", seq: str = "", shot: str = ""
) -> dict[str, Any]:
    if not project_exists(project):
        raise HTTPException(status_code=404, detail=f"Projet inconnu : {project}")
    if software not in _IMPORTABLE:
        raise HTTPException(status_code=400, detail=f"Logiciel inconnu : {software}")
    if not (type and name) and not (seq and shot):
        raise HTTPException(status_code=400, detail="Il faut un asset (type et nom) ou un plan (séquence et plan)")

    entity = {"type": type, "name": name, "ep": ep, "seq": seq, "shot": shot}
    return asdict(importer_api.find_entity_files(get_project_path(project), entity, _IMPORTABLE[software]))
