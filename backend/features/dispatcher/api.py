"""Public door of the dispatcher (ADR 0067): the only module other code imports from features.dispatcher.

The engine is the flux_dispatcher brick (bricks/flux_dispatcher). This door plugs into it what only the
FLUX backend knows: where the settings files of a FLUX project are (CONFIG/dispatcher.json, overridden by
<project>/_flux_setup/dispatcher.json) and the Tractor backend (render.json settings, Tractor bridge).
The Dispatcher nodes, the ForEach dispatch mode of the Flows engine and the RenderShot planner go through
the functions below; their names are the ones callers used before the brick existed.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from core import paths
from core.project_setup import setup_path
from flux_dispatcher import (
    FILE_NAME,
    FINAL_STATES,
    Dispatcher,
    DispatchError,
    DispatchJob,
    DispatchTask,
    JobReport,
    LocalBackend,
    Settings,
    SettingsFiles,
    make_task,
)

from features.dispatcher.render_shot import plan as plan_render_shot
from features.dispatcher.tractor_backend import TractorBackend

__all__ = [
    "FINAL_STATES",
    "DispatchError",
    "DispatchJob",
    "DispatchTask",
    "backend_name",
    "cancel",
    "check_programs",
    "dispatcher",
    "effective_config",
    "farm_path",
    "pipe_settings_file",
    "plan_render_shot",
    "status",
    "submit",
    "task",
]


@cache
def dispatcher() -> Dispatcher:
    """The dispatcher of this backend process, built on first use (the local jobs live in it)."""
    return Dispatcher({"local": LocalBackend(), "tractor": TractorBackend()}, settings_files)


def pipe_settings_file() -> Path | None:
    """CONFIG/dispatcher.json of the pipe; None before the first-launch setup (no FLUX root yet)."""
    try:
        return paths.get_config_dir() / FILE_NAME
    except RuntimeError:
        return None


def settings_files(project_path: Path | None) -> SettingsFiles:
    """The pipe settings file, and the project one when *project_path* is given."""
    project_file = setup_path(Path(project_path), FILE_NAME) if project_path else None
    return SettingsFiles(pipe=pipe_settings_file(), project=project_file)


def effective_config(project_path: Path | None) -> Settings:
    """The dispatcher settings of the pipe, overridden by the project at *project_path*."""
    return dispatcher().settings(project_path)


def backend_name(project_path: Path | None) -> str:
    """The backend jobs of this project go to ("local" or "tractor")."""
    return dispatcher().backend_name(project_path)


def check_programs(programs: list[str], project_path: Path | None) -> str:
    """The backend name, once every program is declared in the settings (a dry run checks it too)."""
    return dispatcher().check_programs(programs, project_path)


def farm_path(path: str | Path, project_path: Path | None, project: str) -> str:
    """*path* as the tasks of the current backend will see it."""
    return dispatcher().farm_path(path, project_path, project)


def submit(job: DispatchJob, project_path: Path | None) -> JobReport:
    """Send *job* to the backend of the project; the report carries the job id and the backend name."""
    return dispatcher().submit(job, project_path)


def status(job_id: str, project: str = "", user: str = "") -> JobReport:
    """State and counters of a job, read from the backend named in its id."""
    return dispatcher().status(job_id, project, user)


def cancel(job_id: str, project: str = "", user: str = "") -> JobReport:
    """Cancel a job on the backend named in its id."""
    return dispatcher().cancel(job_id, project, user)


def task(title: str, program: str, args: list[object], cwd: str = "") -> DispatchTask:
    """One task of a job: a declared program and its arguments, all as text."""
    return make_task(title, program, args, cwd)
