"""Routes of the `/` commands of the Team chat: a command posts the message and runs its flows on this backend."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from flux_flows.core.ports import Audience, plugged_ports
from flux_flows.infrastructure import runs, store
from flux_flows.services import (
    engine,
    rights,
    team_commands,
)
from flux_flows.ui.route_access import call_or_http_error, flow_roots

router = APIRouter()

WATCHERS: set[asyncio.Task[None]] = set()  # answers waiting for the end of a run, kept or they would be collected


@router.get("/team-commands")
async def get_team_commands(project: str, channel: str | None = None) -> dict[str, Any]:
    """Commands of the active flows (perso of the local user, team, project), for the `/`
    completion of the Team chat; *channel* keeps those allowed there."""
    current = await asyncio.to_thread(rights.current_rights)
    roots = flow_roots(current["user"], project)
    return {"commands": await call_or_http_error(team_commands.commands, roots, channel or "general")}


class TeamCommandBody(BaseModel):
    project: str
    text: str = Field(max_length=4000)
    channel: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")
    reply_to: str | None = Field(default=None, max_length=80)


def _channel_audience(project: str, channel: str, user: str) -> tuple[bool, Audience | None]:
    """(sees, audience) of a channel for *user*: audience None = everyone (general)."""
    audience = plugged_ports().chat.channel_audience(project, channel)
    return audience is None or audience(user), audience


async def _reply_when_failed(run: engine.Run, project: str, cmd: dict[str, Any], audience: Audience | None) -> None:
    """A FLUX answer in the thread when a command run does not end ok."""
    if run.task is not None:
        with suppress(asyncio.CancelledError, Exception):  # the record says what happened
            await run.task
    status, error = run.record.get("status"), run.record.get("error")
    if status == "ok":
        return
    why = {"cancelled": "annule", "skipped": "deja en cours"}.get(status or "", error or status or "erreur")
    text = f"/{cmd['command']} : le flow {run.flow_name} n'a pas abouti ({why})"
    await asyncio.to_thread(
        plugged_ports().chat.post_message,
        team_commands.REPLY_NAME,
        text,
        project,
        channel=cmd["channel"],
        reply_to=cmd["thread"],
        via=cmd["user"],
        audience=audience,
    )


@router.post("/team-commands/run")
async def run_team_command(body: TeamCommandBody) -> dict[str, Any]:
    """`/name args` typed in the Team chat: the message is posted (the team sees it), then
    every active flow with a TeamCommand of that name runs on THIS backend (409 when none)."""
    parsed = team_commands.parse(body.text)
    if parsed is None:
        raise HTTPException(status_code=400, detail={"message": "Une commande commence par / suivi de son nom"})
    name, args, rest = parsed
    current = await asyncio.to_thread(rights.current_rights)
    user = current["user"]
    channel = body.channel or "general"
    sees, audience = await asyncio.to_thread(_channel_audience, body.project, channel, user)
    if not sees:
        raise HTTPException(status_code=403, detail={"message": f"Tu ne vois pas le canal #{channel}"})
    roots = flow_roots(user, body.project)
    targets = await call_or_http_error(team_commands.listeners, roots, name, channel)
    if not targets:
        raise HTTPException(
            status_code=409,
            detail={
                "message": f"Aucun flow actif ne repond a /{name} dans #{channel} : un TD pose un TeamCommand "
                "dans un flow et l'active"
            },
        )
    message_id = await asyncio.to_thread(
        plugged_ports().chat.post_message,
        user,
        body.text,
        body.project,
        channel=channel,
        reply_to=body.reply_to,
        audience=audience,
    )
    if message_id is None:
        raise HTTPException(status_code=500, detail={"message": "Impossible d'envoyer le message"})
    cmd = {
        "command": name,
        "args": args,
        "text": rest,
        "user": user,
        "channel": channel,
        "message_id": message_id,
        "thread": body.reply_to or message_id,
    }
    out: list[dict[str, Any]] = []
    for t in targets:
        flow = (await call_or_http_error(store.read_flow, roots, t["scope"], t["flow"], t["version"]))["flow"]
        folder = runs.runs_dir(t["scope"], project=body.project, user=user)
        new_run = engine.Run(
            flow,
            scope=t["scope"],
            project=body.project,
            user=user,
            version=t["version"],
            event=t["node"],
            payload=dict(cmd),
            folder=folder,
        )
        record = await engine.manager().submit(new_run)
        watcher = asyncio.create_task(_reply_when_failed(new_run, body.project, cmd, audience))
        WATCHERS.add(watcher)
        watcher.add_done_callback(WATCHERS.discard)
        out.append(
            {
                "flow": t["flow"],
                "scope": t["scope"],
                "run_id": record["run_id"],
                "status": record["status"],
                "error": record.get("error"),
            }
        )
    return {"message_id": message_id, "runs": out}
