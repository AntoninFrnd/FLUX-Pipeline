"""Dispatcher backend "tractor" (ADR 0067 over ADR 0015), plugged into the flux_dispatcher brick.

A generic Alfred job: one Task / RemoteCmd per dispatcher task, with the guards of the render job builder
(Tcl-safe words, no drive letter in a real spool). The connection settings are those of the project
render.json: engine, bridge, Tractor project, envkeys, dry_run. While dry_run is on (school phase 0 not
done), submit writes the .alf and .json and spools nothing; the job state is then "simulated". Status and
cancel go through the Tractor bridge (cancel = kill, refused on a job this FLUX user did not spool, like
the Render tab). Leaves with the render brick.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from core import paths
from core.project_setup import setup_dir
from flux_dispatcher import DispatchError, DispatchJob, JobReport

from features.render import api as render_api

NAME = "tractor"
SIMULATED_PREFIX = "sim-"
ALFRED_HEADER = "##AlfredToDo 3.0"

# Tractor job states -> dispatcher states.
STATE_OF_TRACTOR = {
    "active": "active",
    "error": "error",
    "done": "done",
    "waiting": "waiting",
    "paused": "waiting",
    "deleted": "cancelled",
}

# Characters a Tcl word of the Alfred script cannot hold safely ($F is the only allowed $).
UNSAFE_CHARACTERS = re.compile(r"[{}\[\]$]")
UNSAFE_FILE_CHARACTERS = re.compile(r"[^A-Za-z0-9_.-]+")


class TractorBackend:
    """Spools Alfred jobs through the Tractor bridge of the project render settings."""

    def submit(self, job: DispatchJob, command_lines: list[list[str]], settings: dict[str, Any]) -> JobReport:
        """Write the .alf and .json of *job*, then spool it unless the render settings say dry_run."""
        render_settings = _render_settings(job.project)
        simulate = _is_simulation(render_settings)
        job.metadata = {"flux_project": job.project, "user": job.user, **job.metadata}

        alfred = to_alf(job, command_lines, render_settings, strict=not simulate)
        alf_path, json_path = _write_job_files(job, command_lines, alfred)
        files = {"alf": str(alf_path), "json": str(json_path)}

        if simulate:
            job_id = f"{NAME}:{SIMULATED_PREFIX}{alf_path.stem}"
            return {"job_id": job_id, "dry_run": True, "tasks": len(command_lines), "files": files}

        try:
            result = render_api.call_tractor_bridge("spool", render_settings, job.user, alf_path=str(alf_path))
        except render_api.TractorBridgeError as exc:
            raise DispatchError(f"Tractor : {exc}") from exc

        tractor_id = result.get("jid")
        if tractor_id is None:
            message = result.get("output") or "sans message"
            raise DispatchError(f"Tractor n'a pas rendu de numero de job ({message})")
        return {"job_id": f"{NAME}:{int(tractor_id)}", "dry_run": False, "tasks": len(command_lines), "files": files}

    def status(self, raw_id: str, project: str, user: str) -> JobReport:
        """State and counters of the Tractor job; a simulated job stays "simulated"."""
        if raw_id.startswith(SIMULATED_PREFIX):
            return _empty_report(raw_id, "simulated")

        try:
            tractor_id = int(raw_id)
            answer = render_api.call_tractor_bridge("jobs", _render_settings(project), user, jid=tractor_id)
        except (render_api.TractorBridgeError, ValueError) as exc:
            raise DispatchError(f"Tractor : {exc}") from exc

        found = _find_job(answer.get("jobs") or [], tractor_id)
        if found is None:
            # Gone from Tractor: deleted by someone, so it will never run.
            return _empty_report(raw_id, "cancelled")

        number = render_api.tractor_number
        return {
            "job_id": f"{NAME}:{raw_id}",
            "state": STATE_OF_TRACTOR.get(render_api.tractor_job_state(found), "waiting"),
            "total": number(found.get("numTasks")),
            "done": number(found.get("numDone")),
            "errors": number(found.get("numError")),
            "tasks": [],
        }

    def cancel(self, raw_id: str, project: str, user: str) -> JobReport:
        """Kill the Tractor job (only one this FLUX user spooled); a simulated job just says cancelled."""
        if raw_id.startswith(SIMULATED_PREFIX):
            return {"job_id": f"{NAME}:{raw_id}", "cancelled": True, "dry_run": True}

        try:
            render_api.kill_tractor_job(_render_settings(project), user, int(raw_id))
        except (render_api.TractorBridgeError, ValueError) as exc:
            raise DispatchError(f"Tractor : {exc}") from exc
        return {"job_id": f"{NAME}:{raw_id}", "cancelled": True}

    def farm_path(self, path: str | Path, project: str) -> str:
        """The path as the farm sees it (UNC). In simulation a local path is kept as is."""
        text = str(path)
        found = render_api.to_farm_path(text)
        if found:
            return found
        if _is_simulation(_render_settings(project)):
            return text.replace("\\", "/")
        raise DispatchError(f"`{text}` n'est pas vu par la farm (disque local) : utilise un chemin du partage")


def to_alf(job: DispatchJob, command_lines: list[list[str]], settings: dict[str, Any], strict: bool) -> str:
    """Alfred script: Job attributes as in the render job builder, one Task per dispatcher task."""
    commands: list[list[str]] = []
    for command_line in command_lines:
        words: list[str] = []
        for argument in command_line:
            words.append(_safe_word(argument.replace("\\", "/"), "commande", strict))
        commands.append(words)

    lines = [ALFRED_HEADER, "Job " + " ".join(_job_attributes(job, settings)) + " -subtasks {"]
    service = f" -service {render_api.tcl_word(job.service)}" if job.service else ""
    for task, command in zip(job.tasks, commands, strict=True):
        lines.append(f"    Task -title {render_api.tcl_word(_safe_word(task.title, 'tache', False))} -cmds {{")
        lines.append(f"        RemoteCmd {render_api.tcl_command(command)}{service}")
        lines.append("    }")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _job_attributes(job: DispatchJob, settings: dict[str, Any]) -> list[str]:
    word = render_api.tcl_word
    attributes = [
        f"-title {word(_safe_word(job.title, 'titre', False))}",
        f"-projects {word(_safe_word(settings['tractor_project'], 'projet', False))}",
        f"-priority {int(job.priority)}",
    ]

    if int(settings.get("maxactive") or 0) > 0:
        attributes.append(f"-maxactive {int(settings['maxactive'])}")

    if job.start_after:
        try:
            attributes.append(f"-after {word(render_api.after_clause(job.start_after))}")
        except render_api.JobValidationError as exc:
            raise DispatchError(str(exc)) from exc

    if job.service:
        attributes.append(f"-service {word(_safe_word(job.service, 'service', False))}")

    declared_envkeys: list[object] = settings.get("envkeys") or []
    envkeys: list[str] = []
    for key in declared_envkeys:
        envkeys.append(_safe_word(str(key), "envkey", False))
    if envkeys:
        attributes.append(f"-envkey {word(' '.join(envkeys))}")

    metadata: dict[str, str] = {}
    for key, value in job.metadata.items():
        metadata[str(key)] = _safe_word(str(value), "metadata", False)
    if metadata:
        attributes.append(f"-metadata {word(json.dumps(metadata, sort_keys=True))}")

    return attributes


def _safe_word(text: str, what: str, strict: bool) -> str:
    """*text* unchanged once it is safe in a Tcl word; *strict* also refuses a drive letter (real spool)."""
    if UNSAFE_CHARACTERS.search(text.replace("$F", "")):
        raise DispatchError(f"{what} : caractere non supporte dans `{text}` (accolades, crochets, antislash, $)")
    if strict and render_api.is_drive_letter_path(text):
        raise DispatchError(
            f"{what} : `{text}` (lettre de lecteur) n'est pas vu par le compte de la farm, utilise un chemin UNC"
        )
    return text


def _write_job_files(job: DispatchJob, command_lines: list[list[str]], alfred: str) -> tuple[Path, Path]:
    folder = _record_dir(job)
    folder.mkdir(parents=True, exist_ok=True)
    stem = UNSAFE_FILE_CHARACTERS.sub("_", job.title) or "job"
    alf_path = folder / f"{stem}.alf"
    json_path = folder / f"{stem}.json"

    tasks = [{"title": task.title, "argv": command} for task, command in zip(job.tasks, command_lines, strict=True)]
    record = {"title": job.title, "user": job.user, "project": job.project, "tasks": tasks}
    alf_path.write_text(alfred, encoding="utf-8")
    json_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return alf_path, json_path


def _record_dir(job: DispatchJob) -> Path:
    if job.record_dir:
        return Path(job.record_dir)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return setup_dir(paths.get_project_path(job.project)) / "dispatch" / stamp


def _render_settings(project: str) -> dict[str, Any]:
    if not project:
        raise DispatchError("Backend tractor : un projet est requis (reglages render.json du projet)")
    return render_api.effective_render_settings(project)


def _is_simulation(render_settings: dict[str, Any]) -> bool:
    return render_settings.get("dry_run") is True


def _find_job(jobs: list[Any], tractor_id: int) -> dict[str, Any] | None:
    for job in jobs:
        if isinstance(job, dict):
            found = cast("dict[str, Any]", job)
            if found.get("jid") == tractor_id:
                return found
    return None


def _empty_report(raw_id: str, state: str) -> JobReport:
    return {"job_id": f"{NAME}:{raw_id}", "state": state, "total": 0, "done": 0, "errors": 0, "tasks": []}
