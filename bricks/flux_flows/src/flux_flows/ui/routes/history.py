"""Routes of the runs: their history, one run, its cancel, and the live events of the websocket."""

from __future__ import annotations

import asyncio
import socket
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from flux_flows.infrastructure import events, runs
from flux_flows.services import (
    engine,
    rights,
    scheduler,
)
from flux_flows.ui.route_access import http_error

router = APIRouter()


def _run_folders(user: str | None, project: str | None) -> list[Path | None]:
    folders = [runs.runs_dir("team"), runs.runs_dir("perso", user=user)]
    if project:
        folders.append(runs.runs_dir("project", project=project))
    return folders


def _matches(rec: dict[str, Any], **wanted: str | None) -> bool:
    given = {key: value for key, value in wanted.items() if value is not None}
    return all(rec.get(key) == value for key, value in given.items())


@router.get("/runs")
async def list_runs(
    flow: str | None = None,
    scope: str | None = None,
    project: str | None = None,
    status: str | None = None,
    mode: str | None = None,
    event: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Run summaries, newest first: records on disk plus this backend's live and recent runs."""
    current = await asyncio.to_thread(rights.current_rights)
    limit = max(1, min(limit, 500))
    try:
        listed = await asyncio.to_thread(
            runs.list_runs,
            _run_folders(current["user"], project),
            flow=flow,
            status=status,
            mode=mode,
            scope=scope,
            event=event,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc)}) from exc
    mgr = engine.manager()
    by_id = {r["run_id"]: r for r in listed}
    # Memory wins: a live run is fresher than its last write; a run without folder is only here.
    for rec in [mgr.get(i) for i in list(mgr.live)] + list(mgr.finished.values()):
        if (
            rec
            and _matches(rec, flow=flow, status=status, mode=mode, scope=scope)
            and (event is None or runs.trigger_matches(rec, event))
        ):
            by_id[rec["run_id"]] = runs.summary(rec)
    return sorted(by_id.values(), key=lambda r: r["run_id"], reverse=True)[:limit]


async def _find_run(run_id: str, project: str | None) -> dict[str, Any]:
    record = engine.manager().get(run_id)
    if record is None:
        current = await asyncio.to_thread(rights.current_rights)
        record = await asyncio.to_thread(runs.find_run, _run_folders(current["user"], project), run_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"message": f"run {run_id} introuvable"})
    return record


@router.get("/runs/{run_id}")
async def get_run(run_id: str, project: str | None = None) -> dict[str, Any]:
    """Full record (nodes, links, logs, report): the truth after a WS reconnection."""
    return await _find_run(run_id, project)


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str, project: str | None = None) -> dict[str, Any]:
    """Cancel a run of this backend: TD box, or the artist who launched it."""
    record = await _find_run(run_id, project)
    current = await asyncio.to_thread(rights.current_rights)
    if not current.get("td") and record.get("user") != current.get("user"):
        raise http_error(rights.FlowRightsError("td"))
    status = engine.manager().cancel(run_id)
    if status is None:
        raise HTTPException(
            status_code=409,
            detail={"message": "run termine ou lance sur un autre poste", "status": record.get("status")},
        )
    return {"status": status}


@router.websocket("/ws")
async def flows_websocket(websocket: WebSocket) -> None:
    """Live run messages (01 §10). Client -> server: {"type": "subscribe", "run_id"?, "flow"?}."""
    await websocket.accept()
    sub = events.subscribe()

    async def reader() -> None:
        while True:
            received = await websocket.receive_json()
            msg = cast("dict[str, Any]", received) if isinstance(received, dict) else {}
            if msg.get("type") == "subscribe":
                sub.set_filter(msg.get("run_id"), msg.get("flow"))

    read_task = asyncio.create_task(reader())
    try:
        sched = scheduler.get()
        host = sched.info() if sched is not None else {"holder": None, "since": None}
        await websocket.send_json(
            {
                "type": "hello",
                "holder": host.get("holder"),
                "me": socket.gethostname(),
                "since": host.get("since"),
                "running": engine.manager().running(),
            }
        )
        while True:
            get_task = asyncio.create_task(sub.get())
            done, _ = await asyncio.wait({get_task, read_task}, return_when=asyncio.FIRST_COMPLETED)
            if get_task not in done:  # the client left
                get_task.cancel()
                break
            await websocket.send_json(get_task.result())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        read_task.cancel()
        events.unsubscribe(sub)
