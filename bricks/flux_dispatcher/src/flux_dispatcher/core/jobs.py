"""A dispatcher job, whatever the farm manager behind it (ADR 0067).

A job is a list of tasks; a task starts one declared program (settings "programs") with a list of
arguments, never through a shell. Every backend reports the same states: waiting, active, done, error,
cancelled, and simulated (a dry run: nothing ran). A job id carries its backend ("local:a1b2"), so a job
keeps its backend even if the settings change after it was sent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

STATES = ("waiting", "active", "done", "error", "cancelled", "simulated")
FINAL_STATES = ("done", "error", "cancelled", "simulated")

# What a backend answers (job id, state, counters...): plain JSON, it goes straight to the flow nodes.
JobReport = dict[str, Any]


class DispatchError(RuntimeError):
    """A job cannot be sent, read or cancelled. The message says what to do."""


@dataclass
class DispatchTask:
    """One task: a program declared in the settings and its arguments, all as text."""

    title: str
    program: str
    args: list[str] = field(default_factory=list[str])
    cwd: str = ""


@dataclass
class DispatchJob:
    """A job to send: its tasks and how the farm should schedule them."""

    title: str
    user: str
    project: str  # FLUX project name, "" = none
    tasks: list[DispatchTask] = field(default_factory=list[DispatchTask])
    priority: int = 100
    start_after: str = ""  # "YYYY-MM-DDTHH:MM" local time, empty = now
    service: str = ""  # farm blade selection (Tractor service key), empty = any
    metadata: dict[str, str] = field(default_factory=dict[str, str])
    record_dir: str = ""  # where the job files (.alf, .json) go, empty = backend default


class JobBackend(Protocol):
    """Where the tasks of a job run: this workstation, a farm manager..."""

    def submit(self, job: DispatchJob, command_lines: list[list[str]], settings: dict[str, Any]) -> JobReport:
        """Start *job*; *command_lines* holds one resolved argument list per task, executable first."""
        ...

    def status(self, raw_id: str, project: str, user: str) -> JobReport:
        """State and counters of the job *raw_id* (its id without the backend prefix)."""
        ...

    def cancel(self, raw_id: str, project: str, user: str) -> JobReport:
        """Stop the job *raw_id*: no new task starts, the running ones end."""
        ...

    def farm_path(self, path: str | Path, project: str) -> str:
        """*path* as the tasks of this backend will see it."""
        ...


def make_task(title: str, program: str, args: list[object], cwd: str = "") -> DispatchTask:
    """One task built from loose values (flow inputs): everything becomes text."""
    return DispatchTask(
        title=str(title), program=str(program), args=[str(argument) for argument in args], cwd=str(cwd or "")
    )


def split_job_id(job_id: str) -> tuple[str, str]:
    """("local", "a1b2") from "local:a1b2"; an id without its backend is refused."""
    backend, separator, raw_id = str(job_id or "").partition(":")
    if not separator or not raw_id:
        raise DispatchError(f"job_id `{job_id}` invalide : attendu <backend>:<id> (sortie job_id de Submit)")
    return backend, raw_id


def count_tasks(tasks: list[dict[str, Any]]) -> dict[str, int]:
    """Total, done and error counters of a list of task reports."""
    done = 0
    errors = 0
    for task in tasks:
        if task.get("state") == "done":
            done += 1
        elif task.get("state") == "error":
            errors += 1
    return {"total": len(tasks), "done": done, "errors": errors}
