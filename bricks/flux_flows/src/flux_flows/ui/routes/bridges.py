"""Routes of the extension bridges: their state, install on this machine, starter flows."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from flux_flows.bridges import extension, flow_templates, installer
from flux_flows.infrastructure import events
from flux_flows.services import rights
from flux_flows.ui.route_access import call_or_http_error, flow_roots, require_right

router = APIRouter()


class BridgeInstallBody(BaseModel):
    exe: str | None = None  # default: found by exe_hints
    overwrite: bool = False  # replace files FLUX did not write (after a backup)


def _bridge(soft: str) -> extension.Extension:
    ext = next((e for e in extension.load_all() if e.soft == soft), None)
    if ext is None:
        raise HTTPException(status_code=404, detail={"message": f"bridge d'extension `{soft}` introuvable"})
    return ext


@router.get("/bridges")
async def list_bridges() -> dict[str, Any]:
    """Extension bridges (P6c, config/extensions/bridges/): manifest, errors, exe found,
    install state on this machine."""

    def _do() -> dict[str, Any]:
        out: list[dict[str, Any]] = []
        for ext in extension.load_all():
            row = ext.to_dict()
            exe = extension.find_exe(ext) if ext.manifest else None
            row["exe"] = exe
            row["install"] = installer.status(ext, exe) if ext.ok else None
            out.append(row)
        folder = extension.bridges_dir()
        return {"dir": str(folder) if folder else None, "bridges": out}

    return await asyncio.to_thread(_do)


@router.post("/bridges/{soft}/install")
async def install_bridge(soft: str, body: BridgeInstallBody) -> dict[str, Any]:
    """Copy the dcc_side script into the soft's folder (this machine). A conflict without
    ``overwrite`` changes nothing: {success: false, conflicts}."""

    ext = _bridge(soft)
    got = await asyncio.to_thread(installer.install, ext, body.exe or extension.find_exe(ext), overwrite=body.overwrite)
    return got


@router.post("/bridges/{soft}/uninstall")
async def uninstall_bridge(soft: str, body: BridgeInstallBody) -> dict[str, Any]:

    ext = _bridge(soft)
    return await asyncio.to_thread(installer.uninstall, ext, body.exe or extension.find_exe(ext))


class BridgeFlowsBody(BaseModel):
    scene_ext: str = ".scene"  # extension of the soft's scene (.max): the publish template
    overwrite: bool = False


@router.post("/bridges/{soft}/flows")
async def create_bridge_flows(soft: str, body: BridgeFlowsBody) -> dict[str, Any]:
    """Write <prefix>_instance and <prefix>_publish (team nodes) from the bridge (Team TD)."""

    current = await require_right(rights.ADMIN, "team")
    ext = _bridge(soft)
    try:
        done = await call_or_http_error(
            flow_templates.create_flows,
            ext,
            flow_roots(current["user"], None),
            user=current["user"] or "",
            scene_ext=body.scene_ext,
            overwrite=body.overwrite,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc)}) from exc
    for row in done:
        if row["status"] == "written":
            events.emit(
                {"type": "flow_changed", "flow": row["name"], "scope": "team", "project": None, "by": current["user"]}
            )
    return {"flows": done}
