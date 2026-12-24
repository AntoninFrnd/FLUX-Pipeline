"""Route that runs a flow: the draft, a dry run or the active version."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from flux_flows.core.model import Flow
from flux_flows.infrastructure import runs, store
from flux_flows.infrastructure.store import FlowStoreError
from flux_flows.services import (
    engine,
    page_inputs,
    rights,
)
from flux_flows.ui.route_access import call_or_http_error, flow_roots, log, parse_flow_body, require_right

router = APIRouter()


def _note_dry_run(run: engine.Run, root: Path, name: str, version: int) -> None:
    """When the dry run of *version* ends ``ok``: state.json dry_run_ok (activation, 01 §8)."""

    def done(_task: asyncio.Task[None]) -> None:
        if run.record.get("status") != "ok":
            return
        note = {
            "version": version,
            "run_id": run.run_id,
            "nodes_simulated": list(run.record["nodes_simulated"]),
            "at": run.record.get("ended"),
        }

        def change(state: dict[str, Any]) -> bool:
            state["dry_run_ok"] = note
            return True

        async def write() -> None:
            try:
                await asyncio.to_thread(store.update_state, root, name, change)
            except (OSError, FlowStoreError) as exc:
                log.warning(
                    "dry run %s of %s not noted, the activation will ask for another: %s", run.run_id, name, exc
                )

        asyncio.get_running_loop().create_task(write())

    cast("asyncio.Task[None]", run.task).add_done_callback(done)


class RunBody(BaseModel):
    scope: str | None = None
    project: str | None = None
    event: str | None = None  # start event id; None = the first manual / button
    values: dict[str, Any] = {}  # interface values (payload of the event)
    dry_run: bool = False  # on the saved file, never on a draft (01 §5)
    draft: dict[str, Any] | None = None  # editor document: runs without creating a version (A7)
    base_revision: int | None = None  # revision the draft was loaded from (kept in the record)
    version: int | None = None  # dry run of a frozen version (activation dialog)
    button: str | None = None  # page flow: run as a click on this button, with values (T1)


def _page_click(flow: Flow, event: str | None, button: str, values: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """(start node, payload) of a Run / dry run that plays a click on a page button: the
    branch of any button, with the field values given (T1: else only the first button with
    the page defaults could be tested). 400 when no InputsPageReader has that button."""
    for nid, node in sorted(flow.nodes.items()):
        if node.type != page_inputs.PAGE_NODE or (event is not None and nid != event):
            continue
        if page_inputs.port_types(node).get(button) == "exec":
            return nid, {"page": str(node.params.get("page") or ""), "button": button, "values": values}
    raise HTTPException(
        status_code=400, detail={"message": f"Aucun InputsPageReader de ce flow n'a de bouton `{button}`"}
    )


@router.post("/{name}/run")
async def run(name: str, body: RunBody) -> dict[str, Any]:
    """Draft run (editor, TD), dry run (saved file, TD) or run of the active version (everyone).
    409 when the run is refused (errors), skipped (run_policy) or the flow is not active."""
    current = await asyncio.to_thread(rights.current_rights)
    roots = flow_roots(current["user"], body.project)
    scope = body.scope or await call_or_http_error(store.resolve, roots, name)
    if scope is None:
        raise HTTPException(status_code=404, detail={"message": f"flow {name} introuvable"})
    version, draft, base_revision, mode = None, False, body.base_revision, "real"
    if body.draft is not None:
        if body.dry_run:
            raise HTTPException(
                status_code=400,
                detail={"message": "L'essai a blanc tourne sur le fichier enregistre : enregistre d'abord (Ctrl+S)"},
            )
        await require_right(rights.DRAFT, scope)
        flow, draft = parse_flow_body(body.draft, name), True
    elif body.dry_run:
        await require_right(rights.DRAFT, scope)
        got = await call_or_http_error(store.read_flow, roots, scope, name, body.version)
        flow, mode, base_revision = got["flow"], "dry", got["state"].get("revision")
        current_version = got["state"].get("current") or 0
        if body.version is not None:
            version = body.version
        elif current_version and scope != "shipped":
            # The saved working file equal to the frozen `current` counts for the activation.
            frozen = await call_or_http_error(store.read_flow, roots, scope, name, current_version)
            if store.dump_flow(frozen["flow"]) == store.dump_flow(flow):
                version = current_version
    else:
        state = (await call_or_http_error(store.read_flow, roots, scope, name))["state"]
        if not state.get("active") or not state.get("active_version"):
            raise HTTPException(status_code=409, detail={"message": "flow non actif"})
        version = state["active_version"]
        flow = (await call_or_http_error(store.read_flow, roots, scope, name, version))["flow"]
    folder = runs.runs_dir(scope, project=body.project, user=current["user"])
    event, payload = body.event, None
    if body.button:
        event, payload = _page_click(flow, body.event, body.button, body.values)
    new_run = engine.Run(
        flow,
        scope=scope,
        project=body.project,
        user=current["user"],
        mode=mode,
        draft=draft,
        version=version,
        base_revision=base_revision,
        event=event,
        values=body.values,
        payload=payload,
        folder=folder,
    )
    record = await engine.manager().submit(new_run)
    if mode == "dry" and version and scope != "shipped" and new_run.task is not None:
        _note_dry_run(new_run, cast("Path", roots[scope]), name, version)
    if record["status"] in ("refused", "skipped"):
        raise HTTPException(
            status_code=409,
            detail={
                "message": record["error"],
                "run_id": record["run_id"],
                "status": record["status"],
                "issues": record["issues"],
            },
        )
    return {"run_id": record["run_id"], "status": record["status"], "mode": mode}
