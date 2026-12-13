"""Public door of the dispatcher (ADR 0067): the only module other code imports from features.dispatcher.

The Dispatcher nodes and the ForEach dispatch mode of the Flows engine send jobs through here.
submit: the backend comes from the config of the pipe, overridden by the project, and every task
program is resolved through config.programs (a white list). status / cancel: the backend is the
prefix of the job id ("local:..", "tractor:.."), so a job keeps its backend even if the config
changes after it was sent.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from features.dispatcher import config, local_backend, tractor_backend
from features.dispatcher.jobs import FINAL_STATES, DispatchError, DispatchJob, DispatchTask, split_id
from features.dispatcher.render_shot import plan as plan_render_shot

__all__ = [
    "FINAL_STATES",
    "DispatchError",
    "DispatchJob",
    "DispatchTask",
    "backend_name",
    "cancel",
    "check_programs",
    "effective_config",
    "farm_path",
    "plan_render_shot",
    "status",
    "submit",
    "task",
]

LOCAL = "local"
TRACTOR = "tractor"


def effective_config(project_path: Path | None) -> dict[str, Any]:
    """The dispatcher config of the pipe, overridden by the project at *project_path*."""
    try:
        return config.load(project_path)
    except config.ConfigError as exc:
        raise DispatchError(str(exc)) from exc


def backend_name(project_path: Path | None) -> str:
    """The backend jobs of this project go to ("local" or "tractor")."""
    return effective_config(project_path)["backend"]


def check_programs(programs: list[str], project_path: Path | None) -> str:
    """The backend name, once every program is declared in the config (a dry run checks it too)."""
    settings = effective_config(project_path)
    backend = settings["backend"]

    for program in programs:
        _resolve_program(settings, program, backend)

    return backend


def farm_path(path: Any, project_path: Path | None, project: str) -> str:  # noqa: ANN401 - any path-like value
    """*path* as the tasks of the current backend will see it."""
    if backend_name(project_path) == TRACTOR:
        return tractor_backend.farm_path(path, project)
    return local_backend.farm_path(path)


def submit(job: DispatchJob, project_path: Path | None) -> dict[str, Any]:
    """Send *job* to the backend of the project; the result carries the job id and the backend name."""
    if not job.tasks:
        raise DispatchError("Job sans tache : rien a envoyer")

    settings = effective_config(project_path)
    backend = settings["backend"]
    command_lines: list[list[str]] = []
    for job_task in job.tasks:
        executable = _resolve_program(settings, job_task.program, backend)
        command_lines.append([executable, *[str(argument) for argument in job_task.args]])

    if backend == TRACTOR:
        result = tractor_backend.submit(job, command_lines, settings)
    else:
        result = local_backend.submit(job, command_lines, settings)
    return {**result, "backend": backend}


def status(job_id: str, project: str = "", user: str = "") -> dict[str, Any]:
    """State and counters of a job, read from the backend named in its id."""
    backend, raw_id = _split_job_id(job_id)
    if backend == LOCAL:
        return local_backend.status(raw_id)
    return tractor_backend.status(raw_id, project, user)


def cancel(job_id: str, project: str = "", user: str = "") -> dict[str, Any]:
    """Cancel a job on the backend named in its id."""
    backend, raw_id = _split_job_id(job_id)
    if backend == LOCAL:
        return local_backend.cancel(raw_id)
    return tractor_backend.cancel(raw_id, project, user)


def task(title: str, program: str, args: list[Any], cwd: str = "") -> DispatchTask:
    """One task of a job: a declared program and its arguments, all as text."""
    return DispatchTask(
        title=str(title), program=str(program), args=[str(argument) for argument in args], cwd=str(cwd or "")
    )


def _resolve_program(settings: dict[str, Any], program: str, backend: str) -> str:
    try:
        return config.program(settings, program, backend)
    except config.ConfigError as exc:
        raise DispatchError(str(exc)) from exc


def _split_job_id(job_id: str) -> tuple[str, str]:
    backend, raw_id = split_id(job_id)
    if backend not in (LOCAL, TRACTOR):
        raise DispatchError(f"Backend `{backend}` inconnu pour le job {job_id}")
    return backend, raw_id
