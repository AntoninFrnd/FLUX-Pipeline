"""Flows node pack of the farm renders (ADR 0067, ADR 0100 point 2): RenderShot renders a shot or a published USD.

Flows loads this module when the host names it (``registry.use_packs``). The render is planned (LAST frozen to its
vNNN, chunks of frames, husk command lines) and sent by the host, plugged with ``use_render_host``: the FLUX backend
goes through the dispatcher of the pipe. Alone, the pack has nobody to plan a shot: the node says so. This is the only
module of the brick that imports Flows: the node registry and the node contract.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from flux_flows.nodes.contract import NodeContext, NodeError
from flux_flows.nodes.registry import flow_node, port

DRY_PREFIX = "dry:"
ERROR_CODE = "E_DISPATCH"
RENDERERS = ("karma", "renderman")

Values = dict[str, Any]


class RenderRefusedError(Exception):
    """The host cannot plan or send this render; its text is shown on the node."""


class RenderHost(Protocol):
    """What the pipe plugs into RenderShot. Both methods raise RenderRefusedError."""

    def plan(self, request: Values) -> tuple[Any, Values]:
        """The job (title, tasks) and what it renders: usd, output, frames, backend, warnings.

        *request*: project, project_path, user and the values of the node; with ``dry`` nothing is written.
        """
        ...

    def submit(self, job: Any, project_path: Path | None) -> Mapping[str, Any]:  # noqa: ANN401 - the host's own job
        """Send a job made by ``plan``; the answer holds job_id and backend."""
        ...


_host: RenderHost | None = None


def use_render_host(host: RenderHost) -> None:
    """Plug the host that plans and sends the renders."""
    global _host
    _host = host


def simulate_render(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Dry run of RenderShot: the plan, without freezing or sending anything."""
    job, info = _render_plan(ctx, inputs, params, dry=True)
    frames = info["frames"]
    text = (
        f"rendrait {info['usd']} frames {frames[0]}-{frames[1]} ({len(job.tasks)} tache(s), {info['backend']}) "
        f"dans {info['output']}"
    )
    lines = [{"kind": "dispatch", "text_fr": text, "path": info["output"]}]
    lines += [{"kind": "warn", "text_fr": warning} for warning in info["warnings"]]
    return {"lines": lines, "outputs": _render_outputs(info, f"{DRY_PREFIX}{ctx.node_id}")}


@flow_node(
    "dispatcher.render_shot",
    "RenderShot",
    icon="Clapperboard",
    inputs=[
        port("exec", "exec", required=True),
        port(
            "seq",
            "str",
            "Sequence du plan a rendre (ou usd)",
            "Sequence of the shot to render (or usd)",
            "010",
            tokens="seq",
        ),
        port("shot", "str", "Plan a rendre (0010)", "Shot to render (0010)", "0010", tokens="shot"),
        port(
            "usd",
            "path",
            "Ou un USD publie a rendre (a la place du plan)",
            "Or a published USD to render (instead of the shot)",
            "$FLUX/proj/shots/010/0010/usd/stage/last/proj_sq010_sh0010_stage_last.usda",
        ),
        port(
            "frame_start",
            "int",
            "Premiere frame (vide : celle du plan ou du USD)",
            "First frame (empty: the shot's or the USD's)",
            1001,
        ),
        port(
            "frame_end",
            "int",
            "Derniere frame (vide : celle du plan ou du USD)",
            "Last frame (empty: the shot's or the USD's)",
            1100,
        ),
    ],
    outputs=[
        port("then", "exec"),
        port("on_error", "exec"),
        port(
            "job_id", "str", "Le job envoye (a relier a WaitJob)", "The job sent (link it to WaitJob)", "tractor:1234"
        ),
        port(
            "output",
            "dir",
            "Dossier des images (render/vNNN)",
            "Images folder (render/vNNN)",
            "$FLUX/proj/shots/010/0010/render/render/main/v003",
        ),
        port("usd", "path", "USD rendu (version gelee)", "Rendered USD (frozen version)"),
        port("frames", "list[int]", "Plage rendue [debut, fin]", "Rendered range [start, end]", [1001, 1100]),
        port("backend", "str", "Backend du dispatcher (local, tractor)", "Dispatcher backend", "tractor"),
    ],
    params=[
        port(
            "renderer",
            "str",
            "Moteur de rendu husk",
            "husk renderer",
            "karma",
            default="karma",
            choices=RENDERERS,
            labels={"karma": ("Karma", "Karma"), "renderman": ("RenderMan", "RenderMan")},
        ),
        port(
            "chunk_size",
            "int",
            "Frames par tache (vide : config du dispatcher)",
            "Frames per task (empty: dispatcher config)",
            5,
        ),
        port(
            "freeze",
            "bool",
            "Geler LAST -> vNNN avant le rendu (recommande)",
            "Freeze LAST -> vNNN before rendering (recommended)",
            True,
            default=True,
        ),
        port(
            "priority",
            "int",
            "Priorite du job (vide : config du dispatcher)",
            "Job priority (empty: dispatcher config)",
            100,
        ),
    ],
    effect=True,
    simulate=simulate_render,
    shelf=99,
    aliases=["render", "rendu", "husk", "karma", "renderman", "farm", "tractor"],
    doc_fr="Rend un plan (ou un USD publie) avec husk, Karma ou RenderMan : gele LAST -> vNNN, une tache par "
    "paquet de frames, images dans render/vNNN. Envoye au dispatcher du pipe (local ou farm).",
    doc_en="Renders a shot (or a published USD) with husk, Karma or RenderMan: freezes LAST -> vNNN, one task "
    "per chunk of frames, images in render/vNNN. Sent to the dispatcher of the pipe (local or farm).",
)
def render_shot(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Plan the render (freezing LAST), then send its job to the dispatcher."""
    job, info = _render_plan(ctx, inputs, params, dry=False)
    for warning in info["warnings"]:
        ctx.log(warning, "warn")

    try:
        report = _plugged_host().submit(job, _project_path(ctx))
    except RenderRefusedError as exc:
        raise NodeError(str(exc), code=ERROR_CODE) from exc
    ctx.log(f"rendu {job.title} : job {report['job_id']} ({report['backend']}, {len(job.tasks)} tache(s))")
    return _render_outputs(info, report["job_id"])


def _render_plan(ctx: NodeContext, inputs: Values, params: Values, dry: bool) -> tuple[Any, Values]:
    path = _project_path(ctx)
    if path is None:
        raise NodeError("RenderShot : pas de projet, lance le flow dans un projet")
    # A linked input wins over the param of the same name.
    values = {**params, **{key: value for key, value in inputs.items() if value is not None}}
    context = ctx.context or {}
    request = {
        "project": str(context.get("project") or ""),
        "project_path": path,
        "user": str(context.get("user") or ""),
        "seq": str(values.get("seq") or ""),
        "shot": str(values.get("shot") or ""),
        "usd": str(values.get("usd") or ""),
        "renderer": str(values.get("renderer") or "karma"),
        "frame_start": values.get("frame_start"),
        "frame_end": values.get("frame_end"),
        "chunk_size": values.get("chunk_size"),
        "priority": values.get("priority"),
        "freeze": values.get("freeze", True) is not False,
        "dry": dry,
    }
    try:
        return _plugged_host().plan(request)
    except RenderRefusedError as exc:
        raise NodeError(str(exc), code=ERROR_CODE) from exc


def _plugged_host() -> RenderHost:
    if _host is None:
        raise NodeError("RenderShot : aucun dispatcher branche pour preparer le rendu", code=ERROR_CODE)
    return _host


def _render_outputs(info: Values, job_id: str) -> Values:
    return {
        "job_id": job_id,
        "output": info["output"],
        "usd": info["usd"],
        "frames": info["frames"],
        "backend": info["backend"],
    }


def _project_path(ctx: NodeContext) -> Path | None:
    path = (ctx.context or {}).get("project_path")
    return Path(path) if path else None
