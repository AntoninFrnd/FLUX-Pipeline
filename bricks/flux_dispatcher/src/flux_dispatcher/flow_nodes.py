"""Flows node pack of the dispatcher (ADR 0067, ADR 0100 point 2): Submit, JobStatus, WaitJob, CancelJob.

Flows loads this module when the host names it (``registry.use_packs``). The nodes send work to the
dispatcher of the pipe, never to a named farm manager. Alone, they use a dispatcher with the local
backend and no settings files; the FLUX backend plugs in its own (pipe and project settings, Tractor)
with ``use_dispatcher``. This is the only module of the brick that imports Flows: the node registry
and the node contract.

Submit and Cancel act on the world: simulated in a dry run (job id "dry:<node>", nothing sent).
JobStatus and WaitJob only read: on a "dry:" id they answer "simulated". Inside a ForEach in mode
dispatch, Submit adds its tasks to the job of the loop, which the engine sends at ForEachEnd.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any, cast

from flux_flows.nodes.contract import NodeContext, NodeError
from flux_flows.nodes.registry import flow_node, port

from flux_dispatcher.core.jobs import FINAL_STATES, DispatchError, DispatchJob, DispatchTask, JobReport, make_task
from flux_dispatcher.infrastructure.local_backend import NAME as LOCAL
from flux_dispatcher.infrastructure.local_backend import LocalBackend
from flux_dispatcher.infrastructure.settings_files import SettingsFiles
from flux_dispatcher.services.dispatching import Dispatcher

DRY_PREFIX = "dry:"
DEFAULT_PRIORITY = 100
ERROR_CODE = "E_DISPATCH"
WAIT_MIN_INTERVAL_S = 5.0
WAIT_FIRST_INTERVAL_S = 1.0

Values = dict[str, Any]

_EXEC = port("exec", "exec", required=True)
_EXITS = [port("then", "exec"), port("on_error", "exec")]
_JOB_IN = port(
    "job_id",
    "str",
    "Le job a suivre (sortie job_id de Submit ou RenderShot)",
    "The job to follow (job_id output of Submit or RenderShot)",
    "local:1a2b3c4d5e",
    required=True,
)
_STATE = port(
    "state",
    "str",
    "waiting, active, done, error, cancelled, ou simulated (essai a blanc, Tractor en simulation)",
    "waiting, active, done, error, cancelled, or simulated (dry run, Tractor simulation)",
    "done",
)
_COUNTS = [
    port("done", "int", "Taches finies", "Tasks done", 3),
    port("total", "int", "Taches du job", "Tasks of the job", 4),
    port("errors", "int", "Taches en erreur", "Tasks in error", 0),
]


@cache
def standalone_dispatcher() -> Dispatcher:
    """The dispatcher used when no host plugged one: local backend, no settings files."""
    return Dispatcher({LOCAL: LocalBackend()}, lambda _project_path: SettingsFiles(pipe=None, project=None))


_dispatcher_source: Callable[[], Dispatcher] = standalone_dispatcher


def use_dispatcher(source: Callable[[], Dispatcher]) -> None:
    """Plug the host's dispatcher; *source* is called at each node run, so a host may rebuild it."""
    global _dispatcher_source
    _dispatcher_source = source


# -- Submit -----------------------------------------------------------------------------------------


def simulate_submit(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Dry run of Submit: checks the programs, sends nothing (a dispatch loop still collects the tasks)."""
    tasks = tasks_of(inputs, params)
    backend = _check_programs(ctx, tasks)

    batch = ctx.dispatch_batch()
    if batch is not None:
        _add_to_batch(batch, ctx, inputs, params, tasks)
        where = "ajouterait au job de la boucle"
        job_id = ""
    else:
        where = f"enverrait au dispatcher ({backend})"
        job_id = f"{DRY_PREFIX}{ctx.node_id}"

    programs = ", ".join(sorted({task.program for task in tasks}))
    lines = [{"kind": "dispatch", "text_fr": f"{where} : {len(tasks)} tache(s), {programs}"}]
    return {"lines": lines, "outputs": {"job_id": job_id, "backend": backend, "tasks": len(tasks)}}


@flow_node(
    "dispatcher.submit",
    "Submit",
    icon="Rocket",
    inputs=[
        _EXEC,
        port(
            "tasks",
            "list[any]",
            "Une entree par tache : une liste d'arguments, ou {program, args, title}",
            "One entry per task: a list of arguments, or {program, args, title}",
            [["--frame", "1"], ["--frame", "2"]],
        ),
        port(
            "args",
            "list[str]",
            "Arguments de la tache unique (sans tasks)",
            "Arguments of the single task (without tasks)",
            ["-c", "print('ok')"],
        ),
        port("title", "str", "Titre du job (vide : nom du flow)", "Job title (empty: flow name)", "cache sim SH010"),
    ],
    outputs=[
        *_EXITS,
        port(
            "job_id",
            "str",
            "Le job envoye, a relier a JobStatus, WaitJob ou CancelJob (vide dans une "
            "boucle dispatch : le job part a ForEachEnd)",
            "The job sent, link it to JobStatus, WaitJob or "
            "CancelJob (empty in a dispatch loop: the job leaves at ForEachEnd)",
            "local:1a2b3c4d5e",
        ),
        port(
            "backend",
            "str",
            "Backend choisi par la config du dispatcher (local, tractor)",
            "Backend chosen by the dispatcher config (local, tractor)",
            "local",
        ),
        port("tasks", "int", "Nombre de taches envoyees", "Number of tasks sent", 2),
    ],
    params=[
        port(
            "program",
            "str",
            "Programme lance par chaque tache : un des programmes declares dans la "
            "config du dispatcher (husk, hython, mayapy...)",
            "Program each task starts: one of the programs declared in the dispatcher config (husk, hython, mayapy...)",
            "hython",
        ),
        port(
            "priority",
            "int",
            "Priorite du job (100 par defaut ; au-dessus passe avant les autres equipes sur la farm)",
            "Job priority (100 by default; above goes before the other teams on the farm)",
            DEFAULT_PRIORITY,
            default=DEFAULT_PRIORITY,
        ),
        port(
            "start_after",
            "str",
            "Depart differe AAAA-MM-JJTHH:MM, vide = tout de suite",
            "Delayed start YYYY-MM-DDTHH:MM, empty = now",
            "2026-10-24T20:00",
        ),
    ],
    effect=True,
    simulate=simulate_submit,
    shelf=95,
    aliases=["farm", "dispatcher", "envoyer", "job", "tractor", "deadline", "queue", "soumettre"],
    doc_fr="Envoie un job au dispatcher du pipe : une tache par entree de tasks, chacune lance un programme "
    "declare (jamais de commande libre). Le backend (local, Tractor...) vient de la config du "
    "dispatcher, pas du flow.",
    doc_en="Sends a job to the dispatcher of the pipe: one task per entry of tasks, each starts a declared "
    "program (never a free command). The backend (local, Tractor...) comes from the dispatcher config, "
    "not from the flow.",
)
def submit(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Send the job, or add its tasks to the job of the enclosing dispatch loop."""
    tasks = tasks_of(inputs, params)

    batch = ctx.dispatch_batch()
    if batch is not None:
        backend = _check_programs(ctx, tasks)
        _add_to_batch(batch, ctx, inputs, params, tasks)
        ctx.log(f"{len(tasks)} tache(s) ajoutee(s) au job de la boucle (envoye a ForEachEnd)")
        return {"job_id": "", "backend": backend, "tasks": len(tasks)}

    try:
        report = _dispatcher_source().submit(_job(ctx, inputs, params, tasks), _project_path(ctx))
    except DispatchError as exc:
        raise _node_error(exc) from exc

    note = " (simulation : rien n'est parti)" if report.get("dry_run") else ""
    ctx.log(f"job {report['job_id']} envoye ({report['backend']}, {report['tasks']} tache(s)){note}")
    return {"job_id": report["job_id"], "backend": report["backend"], "tasks": report["tasks"]}


def tasks_of(inputs: Values, params: Values) -> list[DispatchTask]:
    """The tasks from the `tasks` list, else one task from program + args."""
    program = str(params.get("program") or inputs.get("program") or "").strip()
    listed = inputs.get("tasks")
    if listed is None:
        listed = params.get("tasks")
    if listed:
        return _listed_tasks(listed, program)

    if not program:
        raise NodeError(
            "Submit attend `program` (un programme declare dans la config du dispatcher) ou `tasks`",
            code="E_PARAM_INVALID",
        )
    args: object = inputs.get("args")
    if args is None:
        args = params.get("args") or []
    title = str(inputs.get("title") or params.get("title") or "tache 1")
    return [make_task(title, program, _as_list(args))]


def _listed_tasks(listed: object, program: str) -> list[DispatchTask]:
    """One task per entry: an argument list, or {program, args, title, cwd}."""
    if not isinstance(listed, (list, tuple)):
        raise NodeError("tasks : liste attendue (une entree par tache)", code="E_PARAM_INVALID")

    items = list(cast("list[object] | tuple[object, ...]", listed))
    tasks: list[DispatchTask] = []
    for number, item in enumerate(items, start=1):
        default_title = f"tache {number}"
        if isinstance(item, dict):
            entry = cast(Values, item)
            task_program = str(entry.get("program") or program)
            args = _as_list(entry.get("args") or [])
            title = str(entry.get("title") or default_title)
            cwd = str(entry.get("cwd") or "")
        else:
            task_program = program
            args = _as_list(item)
            title = default_title
            cwd = ""
        if not task_program:
            raise NodeError(
                f"tache {number} : pas de programme (reglage program ou cle program)", code="E_PARAM_INVALID"
            )
        tasks.append(make_task(title, task_program, args, cwd))
    return tasks


def _as_list(value: object) -> list[object]:
    """A list or tuple as a list of its items; any other value as a one-item list."""
    if isinstance(value, (list, tuple)):
        return list(cast("list[object] | tuple[object, ...]", value))
    return [value]


def _job(ctx: NodeContext, inputs: Values, params: Values, tasks: list[DispatchTask]) -> DispatchJob:
    priority = params.get("priority")
    return DispatchJob(
        title=_job_title(ctx, inputs, params),
        user=_context_text(ctx, "user"),
        project=_context_text(ctx, "project"),
        tasks=tasks,
        priority=int(priority) if priority not in (None, "") else DEFAULT_PRIORITY,
        start_after=str(params.get("start_after") or ""),
        metadata={"flow": str(ctx.flow or ""), "run": str(ctx.run_id or "")},
    )


def _add_to_batch(batch: Values, ctx: NodeContext, inputs: Values, params: Values, tasks: list[DispatchTask]) -> None:
    batch["tasks"].extend(tasks)
    batch.setdefault("title", _job_title(ctx, inputs, params))
    # The dry run leaves the loop's priority alone: only a real run sets it.
    if not ctx.dry and params.get("priority") not in (None, ""):
        batch.setdefault("priority", int(params["priority"]))


def _check_programs(ctx: NodeContext, tasks: list[DispatchTask]) -> str:
    """The backend name, once every program is declared (the dry run checks it too)."""
    try:
        return _dispatcher_source().check_programs([task.program for task in tasks], _project_path(ctx))
    except DispatchError as exc:
        raise _node_error(exc) from exc


# -- JobStatus / WaitJob / CancelJob -----------------------------------------------------------------


@flow_node(
    "dispatcher.status",
    "JobStatus",
    icon="Gauge",
    inputs=[_EXEC, _JOB_IN],
    outputs=[
        *_EXITS,
        _STATE,
        *_COUNTS,
        port(
            "finished",
            "bool",
            "Le job est termine (done, error, cancelled ou simulated)",
            "The job is over (done, error, cancelled or simulated)",
            False,
        ),
    ],
    shelf=96,
    aliases=["etat job", "job status", "farm", "suivi"],
    doc_fr="Lit l'etat d'un job du dispatcher et ses compteurs, sans attendre.",
    doc_en="Reads the state of a dispatcher job and its counters, without waiting.",
)
def status(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """State and counters of the job, without waiting."""
    report = _status(ctx, inputs.get("job_id"))
    return {**_counts(report), "finished": report["state"] in FINAL_STATES}


@flow_node(
    "dispatcher.wait",
    "WaitJob",
    icon="Hourglass",
    inputs=[_EXEC, _JOB_IN],
    outputs=[*_EXITS, _STATE, *_COUNTS],
    params=[
        port(
            "every_s",
            "float",
            "Frequence maximale de lecture de l'etat en secondes (min 5 ; les "
            "premieres lectures sont plus rapprochees : 1, 2, 4 s...)",
            "Maximum state polling interval in seconds (min 5; the first reads come sooner: 1, 2, 4 s...)",
            10,
            default=10,
        ),
        port(
            "timeout_s",
            "float",
            "Attente maximale en secondes (le node echoue apres)",
            "Maximum wait in seconds (the node fails after)",
            3600,
            default=3600,
        ),
    ],
    shelf=97,
    aliases=["attendre job", "wait job", "farm", "fin du job"],
    doc_fr="Attend la fin d'un job du dispatcher. then si tout est fini sans erreur, on_error si une tache "
    "echoue ou si le job est annule.",
    doc_en="Waits for a dispatcher job to end. then when everything finished without error, on_error when a "
    "task fails or the job is cancelled.",
)
def wait(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Poll the job until it ends; fails on error, cancel, timeout or a cancelled run."""
    every = max(WAIT_MIN_INTERVAL_S, float(params.get("every_s") or 10))
    limit = float(params.get("timeout_s") or 3600)
    started = time.monotonic()
    # 1, 2, 4... up to every_s: a short job is seen at once.
    delay = WAIT_FIRST_INTERVAL_S

    while True:
        report = _status(ctx, inputs.get("job_id"))
        state = report["state"]
        if state in ("done", "simulated"):
            return _counts(report)
        if state in ("error", "cancelled"):
            raise NodeError(
                f"Job {report['job_id']} : {state} ({report.get('errors', 0)} tache(s) en erreur)", code=ERROR_CODE
            )
        if time.monotonic() - started >= limit:
            raise NodeError(f"Job {report['job_id']} toujours {state} apres {limit:g} s (timeout_s)", code=ERROR_CODE)
        if ctx.cancelled.wait(delay):
            raise NodeError("Run annule pendant l'attente du job", code=ERROR_CODE)
        delay = min(every, delay * 2)


def simulate_cancel(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Dry run of CancelJob: says which job it would cancel."""
    line = {"kind": "dispatch", "text_fr": f"annulerait le job {inputs.get('job_id') or '?'}"}
    return {"lines": [line], "outputs": {"cancelled": True}}


@flow_node(
    "dispatcher.cancel",
    "CancelJob",
    icon="Ban",
    inputs=[_EXEC, _JOB_IN],
    outputs=[*_EXITS, port("cancelled", "bool", "Le job est annule", "The job is cancelled", True)],
    effect=True,
    simulate=simulate_cancel,
    shelf=98,
    aliases=["annuler job", "kill", "farm", "stop"],
    doc_fr="Annule un job du dispatcher (les taches en cours sont arretees). Sur la farm, seulement un job que "
    "tu as envoye depuis FLUX.",
    doc_en="Cancels a dispatcher job (running tasks are stopped). On the farm, only a job you sent from FLUX.",
)
def cancel(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Cancel the job; a dry-run id has nothing to cancel."""
    job_id = str(inputs.get("job_id") or "").strip()
    if job_id.startswith(DRY_PREFIX):
        return {"cancelled": True}

    try:
        _dispatcher_source().cancel(job_id, _context_text(ctx, "project"), _context_text(ctx, "user"))
    except DispatchError as exc:
        raise _node_error(exc) from exc
    ctx.log(f"job {job_id} annule")
    return {"cancelled": True}


def _status(ctx: NodeContext, job_id: object) -> JobReport:
    """The job's report; a dry run or a "dry:" id answers "simulated" without asking the backend."""
    job_id = str(job_id or "").strip()
    if not job_id:
        raise NodeError("job_id vide : relie la sortie job_id de Submit ou RenderShot", code="E_PARAM_INVALID")
    if ctx.dry or job_id.startswith(DRY_PREFIX):
        return {"job_id": job_id, "state": "simulated", "total": 0, "done": 0, "errors": 0}

    try:
        return _dispatcher_source().status(job_id, _context_text(ctx, "project"), _context_text(ctx, "user"))
    except DispatchError as exc:
        raise _node_error(exc) from exc


def _counts(report: JobReport) -> Values:
    return {
        "state": report["state"],
        "done": report.get("done", 0),
        "total": report.get("total", 0),
        "errors": report.get("errors", 0),
    }


# -- run context ---------------------------------------------------------------------------------------


def _job_title(ctx: NodeContext, inputs: Values, params: Values) -> str:
    return str(inputs.get("title") or params.get("title") or ctx.flow or "job").strip()


def _context_text(ctx: NodeContext, key: str) -> str:
    return str((ctx.context or {}).get(key) or "")


def _project_path(ctx: NodeContext) -> Path | None:
    path = (ctx.context or {}).get("project_path")
    return Path(path) if path else None


def _node_error(exc: DispatchError) -> NodeError:
    return NodeError(str(exc), code=ERROR_CODE)
