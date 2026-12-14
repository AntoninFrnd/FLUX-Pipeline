"""Dispatcher backend "local": the tasks run on this workstation (ADR 0067).

One worker thread per job; at most settings.local.max_parallel tasks run at once on the whole backend
(one shared semaphore). Each task is one subprocess started from an argument list, never a shell. The
jobs live in the memory of the process: they are lost when it restarts. Cancel: no new task starts,
the running ones are terminated.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from flux_dispatcher.core.jobs import DispatchError, DispatchJob, JobReport, count_tasks

NAME = "local"
LOG_TAIL = 4000  # characters of output kept per task
START_TIME_FORMAT = "%Y-%m-%dT%H:%M"
LONGEST_WAIT_S = 30.0  # a delayed job wakes up at least this often to see a cancel


@dataclass
class _LocalTask:
    title: str
    command_line: list[str]
    cwd: str
    state: str = "waiting"
    returncode: int | None = None
    log: str = ""


@dataclass
class _LocalJob:
    raw_id: str
    tasks: list[_LocalTask]
    state: str = "waiting"
    cancelled: threading.Event = field(default_factory=threading.Event)
    processes: dict[int, subprocess.Popen[str]] = field(default_factory=dict[int, subprocess.Popen[str]])


class LocalBackend:
    """Runs the tasks of each job as subprocesses of this process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, _LocalJob] = {}
        self._slots = 0
        self._semaphore = threading.BoundedSemaphore(1)

    def submit(self, job: DispatchJob, command_lines: list[list[str]], settings: dict[str, Any]) -> JobReport:
        """Start *job* in a worker thread; returns at once with its id."""
        start_at = _start_time(job.start_after)
        tasks: list[_LocalTask] = []
        for job_task, command_line in zip(job.tasks, command_lines, strict=True):
            executable = _find_executable(command_line[0])
            tasks.append(_LocalTask(job_task.title, [executable, *command_line[1:]], job_task.cwd))

        record = _LocalJob(raw_id=uuid.uuid4().hex[:10], tasks=tasks)
        with self._lock:
            self._jobs[record.raw_id] = record
        semaphore = self._shared_semaphore(int(settings.get("local", {}).get("max_parallel", 2)))

        worker = threading.Thread(
            target=_run_job, args=(record, semaphore, start_at), name=f"dispatch-{record.raw_id}", daemon=True
        )
        worker.start()
        return {"job_id": f"{NAME}:{record.raw_id}", "dry_run": False, "tasks": len(tasks)}

    def status(self, raw_id: str, project: str = "", user: str = "") -> JobReport:
        """State, counters and output tail of each task of the job."""
        record = self._job(raw_id)
        tasks: list[dict[str, Any]] = []
        for task in record.tasks:
            tasks.append({"title": task.title, "state": task.state, "returncode": task.returncode, "log": task.log})
        return {"job_id": f"{NAME}:{raw_id}", "state": record.state, "tasks": tasks, **count_tasks(tasks)}

    def cancel(self, raw_id: str, project: str = "", user: str = "") -> JobReport:
        """No new task starts; the running ones are terminated."""
        record = self._job(raw_id)
        record.cancelled.set()

        for process in list(record.processes.values()):
            try:
                process.terminate()
            except OSError:
                # Already gone between the copy of the list and here: nothing left to stop.
                continue

        return {"job_id": f"{NAME}:{raw_id}", "cancelled": True}

    def farm_path(self, path: str | Path, project: str = "") -> str:
        """Local tasks see the paths of this workstation as they are."""
        return str(path)

    def _job(self, raw_id: str) -> _LocalJob:
        with self._lock:
            record = self._jobs.get(raw_id)
        if record is None:
            raise DispatchError(f"Job local `{raw_id}` inconnu : les jobs locaux sont perdus au redemarrage de FLUX")
        return record

    def _shared_semaphore(self, slots: int) -> threading.BoundedSemaphore:
        """One semaphore for every job; a new max_parallel replaces it for the jobs sent after."""
        with self._lock:
            if self._slots != slots:
                self._slots = slots
                self._semaphore = threading.BoundedSemaphore(slots)
            return self._semaphore


def _find_executable(executable: str) -> str:
    found = executable if Path(executable).is_file() else shutil.which(executable)
    if not found:
        raise DispatchError(
            f"`{executable}` introuvable sur ce poste : mets son chemin complet dans `programs` de "
            "CONFIG/dispatcher.json"
        )
    return found


def _start_time(start_after: str) -> float | None:
    if not start_after:
        return None
    try:
        return datetime.strptime(start_after[:16], START_TIME_FORMAT).timestamp()
    except ValueError as exc:
        raise DispatchError(f"date de lancement invalide : `{start_after}` (attendu AAAA-MM-JJTHH:MM)") from exc


def _run_job(record: _LocalJob, semaphore: threading.BoundedSemaphore, start_at: float | None) -> None:
    """Worker thread of one job: wait for its start time, then run its tasks within the free slots."""
    if start_at is not None:
        while not record.cancelled.is_set() and time.time() < start_at:
            record.cancelled.wait(min(LONGEST_WAIT_S, max(0.1, start_at - time.time())))

    threads: list[threading.Thread] = []
    for index in range(len(record.tasks)):
        semaphore.acquire()
        if record.cancelled.is_set():
            semaphore.release()
            break
        record.state = "active"
        thread = threading.Thread(target=_run_task_in_slot, args=(record, index, semaphore), daemon=True)
        thread.start()
        threads.append(thread)

    for thread in threads:
        thread.join()

    _finish(record)


def _run_task_in_slot(record: _LocalJob, index: int, semaphore: threading.BoundedSemaphore) -> None:
    try:
        _run_task(record, index)
    finally:
        semaphore.release()


def _run_task(record: _LocalJob, index: int) -> None:
    task = record.tasks[index]
    task.state = "active"
    # No console window pops up on Windows for each task.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

    try:
        process = subprocess.Popen(
            task.command_line,
            cwd=task.cwd or None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            creationflags=flags,
        )
    except OSError as exc:
        task.state = "error"
        task.log = f"lancement impossible : {exc}"
        return

    record.processes[index] = process
    output, _ = process.communicate()
    record.processes.pop(index, None)

    task.log = (output or "")[-LOG_TAIL:]
    task.returncode = process.returncode
    if record.cancelled.is_set():
        task.state = "cancelled"
    elif process.returncode == 0:
        task.state = "done"
    else:
        task.state = "error"


def _finish(record: _LocalJob) -> None:
    """Tasks never started are cancelled; the job state sums up its tasks."""
    for task in record.tasks:
        if task.state == "waiting":
            task.state = "cancelled"

    states = {task.state for task in record.tasks}
    if record.cancelled.is_set():
        record.state = "cancelled"
    elif "error" in states:
        record.state = "error"
    else:
        record.state = "done"
