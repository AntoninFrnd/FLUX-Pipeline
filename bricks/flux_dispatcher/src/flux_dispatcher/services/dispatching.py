"""Send jobs to the backend the settings choose, read and cancel them through the backend in their id.

The dispatcher knows no farm manager: the backends are given to it (the local one from this brick, the
Tractor one from the FLUX backend), and so is the way to find the settings files of a project. Every task
program is resolved through the settings white list before anything is sent.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from flux_dispatcher.core.jobs import DispatchError, DispatchJob, JobBackend, JobReport, split_job_id
from flux_dispatcher.core.settings import Settings, program_executable
from flux_dispatcher.infrastructure.settings_files import SettingsFiles, load_settings

# Finds the settings files of the project at the given folder (None = no project: the pipe file alone).
SettingsLocator = Callable[[Path | None], SettingsFiles]


class Dispatcher:
    """The dispatcher of one pipe: its backends by name and where its settings are."""

    def __init__(self, backends: Mapping[str, JobBackend], locate_settings: SettingsLocator) -> None:
        self._backends = dict(backends)
        self._locate_settings = locate_settings

    def settings(self, project_path: Path | None) -> Settings:
        """The settings of the pipe, overridden by the project at *project_path*."""
        return load_settings(self._locate_settings(project_path))

    def backend_name(self, project_path: Path | None) -> str:
        """The backend the jobs of this project go to ("local" or "tractor")."""
        return str(self.settings(project_path)["backend"])

    def check_programs(self, programs: list[str], project_path: Path | None) -> str:
        """The backend name, once every program is declared in the settings (a dry run checks it too)."""
        settings = self.settings(project_path)
        backend = str(settings["backend"])

        for program in programs:
            program_executable(settings, program, backend)

        return backend

    def farm_path(self, path: str | Path, project_path: Path | None, project: str) -> str:
        """*path* as the tasks of the current backend will see it."""
        backend = self.backend_name(project_path)
        return self._backend(backend).farm_path(path, project)

    def submit(self, job: DispatchJob, project_path: Path | None) -> JobReport:
        """Send *job* to the backend of the project; the report carries the job id and the backend name."""
        if not job.tasks:
            raise DispatchError("Job sans tache : rien a envoyer")

        settings = self.settings(project_path)
        backend = str(settings["backend"])

        command_lines: list[list[str]] = []
        for task in job.tasks:
            executable = program_executable(settings, task.program, backend)
            command_lines.append([executable, *task.args])

        report = self._backend(backend).submit(job, command_lines, settings)
        return {**report, "backend": backend}

    def status(self, job_id: str, project: str = "", user: str = "") -> JobReport:
        """State and counters of a job, read from the backend named in its id."""
        backend, raw_id = split_job_id(job_id)
        return self._backend(backend, job_id).status(raw_id, project, user)

    def cancel(self, job_id: str, project: str = "", user: str = "") -> JobReport:
        """Cancel a job on the backend named in its id."""
        backend, raw_id = split_job_id(job_id)
        return self._backend(backend, job_id).cancel(raw_id, project, user)

    def _backend(self, name: str, job_id: str = "") -> JobBackend:
        found = self._backends.get(name)
        if found is None:
            where = f" pour le job {job_id}" if job_id else ""
            raise DispatchError(f"Backend `{name}` inconnu ou absent de ce poste{where}")
        return found
