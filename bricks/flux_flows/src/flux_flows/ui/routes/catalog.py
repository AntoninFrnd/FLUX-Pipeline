"""Routes of what a flow can use: nodes, rights of the user, token preview, host, events, validation."""

from __future__ import annotations

import asyncio
import re
import socket
from typing import Any

from fastapi import APIRouter, HTTPException
from flux_runtime.files import replace_text
from pydantic import BaseModel

from flux_flows.core import patterns, resolver
from flux_flows.core.model import FlowSchemaError, parse_flow
from flux_flows.core.ports import ProjectSetupError, plugged_ports
from flux_flows.infrastructure import locations
from flux_flows.nodes import registry
from flux_flows.nodes.contract import NodeError
from flux_flows.services import (
    check_net,
    engine,
    rights,
    scheduler,
    validate,
)
from flux_flows.ui.route_access import call_or_http_error, flow_issues, flow_roots, issue_dicts, require_right

router = APIRouter()
TEAM_NODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


@router.get("/catalog")
async def get_catalog(project: str | None = None) -> dict[str, Any]:
    """Node types, families, port types and the team node files that failed to load.
    With *project*, without the nodes of the bricks its pipe.yaml leaves out."""

    def work() -> dict[str, Any]:
        inactive = plugged_ports().settings.inactive_bricks(project) if project else frozenset[str]()
        return registry.catalog(locations.team_nodes_dir(), inactive)

    try:
        return await asyncio.to_thread(work)
    except ProjectSetupError as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc)}) from exc


@router.get("/nodes/template")
async def get_node_template() -> dict[str, Any]:
    """The team node template to copy into config/extensions/nodes/ (reloaded per file, no restart)."""
    path = locations.shipped_dir() / "team_node_template.py"
    folder = locations.team_nodes_dir()
    return {
        "filename": path.name,
        "text": await asyncio.to_thread(path.read_text, encoding="utf-8"),
        "folder": str(folder) if folder else None,
    }


class TeamNodeBody(BaseModel):
    name: str  # file name without .py
    code: str


@router.post("/nodes")
async def post_team_node(body: TeamNodeBody) -> dict[str, Any]:
    """Write a team Python node (NodeWriterDialog, P4): config/extensions/nodes/<name>.py,
    Team TD. The file is written even when it fails to load (the next save fixes it);
    ``error`` = the load error of this file, None when its nodes are in the catalogue."""
    await require_right(rights.ADMIN, "team")
    if not TEAM_NODE_RE.match(body.name):
        raise HTTPException(status_code=400, detail={"message": "nom invalide : minuscules, chiffres, _ (2 a 41)"})
    if registry.MARKER not in body.code:
        raise HTTPException(status_code=400, detail={"message": f"le fichier doit contenir {registry.MARKER}"})
    folder = locations.team_nodes_dir()
    if folder is None:
        raise HTTPException(
            status_code=409, detail={"message": "FLUX_ROOT inconnu : pas de dossier des nodes d'equipe"}
        )
    path = folder / f"{body.name}.py"

    def work() -> str | None:
        replace_text(path, body.code, newline="\n")
        errors = registry.catalog(folder)["node_errors"]
        return next((e["error"] for e in errors if e.get("file") == path.name), None)

    return {"file": str(path), "error": await asyncio.to_thread(work)}


@router.get("/rights")
async def get_rights() -> dict[str, Any]:
    """TD / Team TD boxes of the current user and what they allow (01 §7). A guard, not security."""
    return rights.summary(await asyncio.to_thread(rights.current_rights))


class PreviewBody(BaseModel):
    kind: str  # resolve | pattern
    text: str = ""
    names: list[str] | None = None  # pattern: names to filter
    variables: dict[str, Any] | None = None  # resolve: ${name} values (flow variables, interface)
    path_field: bool = False  # resolve: $FLUX at the head is resolved
    scope: str = "team"
    project: str | None = None


@router.post("/preview")
async def post_preview(body: PreviewBody) -> dict[str, Any]:
    """Live result of a token text or a pattern in the editor (01 §14). Never runs a node."""
    if body.kind == "pattern":
        try:
            return {"result": patterns.filter_names(body.text, body.names or []), "error": None}
        except patterns.PatternError as exc:
            return {"result": None, "error": exc.message, "code": patterns.ERROR_CODE}
    if body.kind != "resolve":
        raise HTTPException(status_code=400, detail={"message": f"kind inconnu `{body.kind}` (resolve, pattern)"})
    current = await asyncio.to_thread(rights.current_rights)
    project = body.project if body.scope == "project" else None
    context = await asyncio.to_thread(engine.base_context, current["user"], project, "preview", "preview")
    variables = body.variables or {}
    try:
        result = resolver.resolve(
            body.text, context, variables.__getitem__, list(variables), path_field=body.path_field
        )
    except NodeError as exc:
        return {"result": None, "error": exc.message, "code": exc.code, **exc.details}
    return {"result": result, "error": None}


@router.get("/host")
async def get_host() -> dict[str, Any]:
    """Who runs the shared active flows (host lock, 01 §9) and what this backend watches."""
    sched = scheduler.get()
    if sched is None:
        return {
            "enabled": scheduler.enabled(),
            "running": False,
            "holder": None,
            "me": socket.gethostname(),
            "is_holder": False,
            "since": None,
            "idle_reason": "planificateur arrete",
            "active_flows": [],
            "watchers": [],
            "over_cap": [],
            "max_watchers": scheduler.MAX_WATCHERS,
        }
    return sched.info()


class EventBody(BaseModel):
    soft: str = "maya"
    scene: str = ""
    port: int | None = None
    pid: int | None = None


@router.post("/events/{kind}")
async def post_event(kind: str, body: EventBody) -> dict[str, Any]:
    """A local event sent by a script in the DCC (proposition of 01 §9): only scene_opened.
    Starts the active flows of this backend whose SceneOpened node matches the soft."""
    if kind != "scene_opened":
        raise HTTPException(status_code=400, detail={"message": f"evenement `{kind}` inconnu (scene_opened)"})
    if body.soft not in scheduler.SCENE_SOFTS:
        raise HTTPException(status_code=400, detail={"message": "soft : maya, houdini ou nuke"})
    sched = scheduler.get()
    if sched is None:
        raise HTTPException(status_code=409, detail={"message": "planificateur des flows arrete sur ce poste"})
    session = {"soft": body.soft, "port": body.port, "pid": body.pid}
    started: list[dict[str, Any]] = []
    for w in sched.scene_watchers(body.soft):
        rec = await sched.fire(w.af, w.node, {"scene": body.scene, "soft": body.soft, "session": session})
        started.append({"flow": w.af.name, "run_id": rec["run_id"], "status": rec["status"]})
    return {"started": started}


class ValidateBody(BaseModel):
    flow: dict[str, Any]
    scope: str = "team"
    project: str | None = None


@router.post("/validate")
async def post_validate(body: ValidateBody) -> dict[str, Any]:
    """Issues of an editor document (debounced by the editor). Never writes anything."""
    current = await asyncio.to_thread(rights.current_rights)
    roots = flow_roots(current["user"], body.project)

    def work() -> list[check_net.Issue]:
        try:
            flow = parse_flow(body.flow)
        except FlowSchemaError:
            return validate.validate_document(body.flow)[1]
        return flow_issues(roots, body.scope, flow, body.project)

    issues = await call_or_http_error(work)
    return {"issues": issue_dicts(issues), "valid": not validate.errors(issues)}
