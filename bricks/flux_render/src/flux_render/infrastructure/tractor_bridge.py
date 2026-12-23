"""Client of the external Tractor bridge (ADR 0015).

FLUX never imports the Tractor API (Python 2.7, proprietary). It runs the bridge script with Tractor's own Python as
a subprocess: one JSON object on stdin, one JSON object on stdout.

  request : {"verb": str, "engine": "host:port", "user": str, "login": str, ...verb args}
  response: {"ok": true, "result": {...}} or {"ok": false, "error": "message"}

Reads hit the real engine even in simulation (dry_run) as soon as the bridge is configured; spool and actions obey it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import cast

from flux_runtime.json_files import JsonEntry

from flux_render.core.job_spec import RenderJobSpec, to_submission

# Job menu of the Dashboard (2026-10-23): retry / skip errors, restart, archive / restore, lock, shuffle, trace.
JOB_ACTIONS = ("kill", "retry", "pause", "resume", "skip_errors", "restart", "archive", "restore",
               "lock", "unlock", "shuffle_top")  # fmt: skip
VERBS = ("spool", "jobs", "tasks", "log", "blades", "maxactive", "ping", "exit_codes", "trace", "priority",
         "reload_limits", *JOB_ACTIONS)  # fmt: skip
ANONYMOUS_USERS = ("", "unknown")  # the backend's user when nobody is logged in to FLUX
_JID_VERBS = ("tasks", "log", "maxactive", "trace", "priority", *JOB_ACTIONS)
_DROPPED_ENV = ("PYTHONHOME", "PYTHONPATH", "PYTHONUSERBASE")
_STDERR_TAIL = 300
_SIMULATION_MSG = "Mode simulation : aucune action sur la farm"
_ANONYMOUS_MSG = "Action refusée : connecte-toi à FLUX (utilisateur)"
_SPOOL_TIMEOUT_S = 60


class BridgeError(RuntimeError):
    """Raised when the Tractor bridge cannot answer (readable French message)."""


class BridgeTimeoutError(BridgeError):
    """No answer in time: the engine may still have done what was asked."""


def call(verb: str, settings: JsonEntry, user: str, timeout: int = 30, **args: object) -> JsonEntry:
    """Run one bridge verb and return its result dict. Raises BridgeError."""
    if verb not in VERBS:
        raise BridgeError(f"Verbe Tractor inconnu : {verb}")
    if verb in _JID_VERBS and not _is_int(args.get("jid")):
        raise BridgeError(f"Tractor : {verb} demande un numéro de job (jid entier)")
    if verb == "spool" and not args.get("alf_path"):
        raise BridgeError("Tractor : spool demande un fichier .alf")
    python, script = _check_configured(settings)

    # Empty engine_user (studio environment): the bridge logs in as the FLUX user name.
    request = {"verb": verb, "engine": settings.get("engine") or "", "user": user or "",
               "login": settings.get("engine_user") or "", **args}  # fmt: skip
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    # Tractor's Python 2.7 must not see the backend's Python 3.
    env = {key: value for key, value in os.environ.items() if key not in _DROPPED_ENV}
    try:
        proc = subprocess.run(
            [python, script], input=json.dumps(request), capture_output=True, text=True,
            timeout=timeout, env=env, creationflags=flags, check=False,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        raise BridgeTimeoutError(f"Pont Tractor : délai dépassé ({timeout} s)") from None
    except OSError as exc:
        raise BridgeError(f"Pont Tractor : lancement impossible ({exc})") from exc
    return _result(proc.stdout, proc.stderr)


def _result(stdout: str, stderr: str) -> JsonEntry:
    try:
        response: object = json.loads(stdout)
    except (ValueError, TypeError):
        response = None
    if not isinstance(response, dict) or "ok" not in response:
        tail = (stderr or "").strip()[-_STDERR_TAIL:]
        message = "Pont Tractor : réponse illisible"
        raise BridgeError(f"{message} ({tail})" if tail else message)
    answer = cast("JsonEntry", response)
    if not answer["ok"]:
        raise BridgeError("Tractor : " + str(answer.get("error") or "erreur inconnue"))
    result = answer.get("result")
    return cast("JsonEntry", result) if isinstance(result, dict) else {}


def _check_configured(settings: JsonEntry) -> tuple[str, str]:
    python = str(settings.get("bridge_python") or "").strip()
    script = str(settings.get("bridge_script") or "").strip()
    if not python or not script or not Path(python).is_file() or not Path(script).is_file():
        raise BridgeError("Pont Tractor non configuré (python du pont : réglages avancés ou environnement du studio)")
    return python, script


def is_configured(settings: JsonEntry) -> bool:
    """True when the bridge python and script exist."""
    try:
        _check_configured(settings)
    except BridgeError:
        return False
    return True


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _reads_off(settings: JsonEntry) -> bool:
    return settings.get("dry_run") is True and not is_configured(settings)


# ── Spool ───────────────────────────────────────────────────────────────────


def write_job_files(spec: RenderJobSpec, out_dir: Path, name: str | None = None, strict: bool = True) -> dict[str, str]:
    """Write <name>.alf and <name>.json (the job record) into *out_dir*, without spooling."""
    submission = to_submission(spec, strict)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = name or re.sub(r"[^A-Za-z0-9_.-]+", "_", spec.title) or "job"
    alf_path = out_dir / f"{stem}.alf"
    json_path = out_dir / f"{stem}.json"
    alf_path.write_text(str(submission["alf"]), encoding="utf-8")
    json_path.write_text(json.dumps(submission, indent=2), encoding="utf-8")
    return {"alf": str(alf_path), "json": str(json_path)}


def spool(spec: RenderJobSpec, settings: JsonEntry, user: str, out_dir: Path) -> JsonEntry:
    """Write the .alf + .json record, then spool it (unless dry_run)."""
    simulate = settings.get("dry_run") is True
    # A simulation may run on a local disk (home tests); a real spool needs UNC paths.
    files = write_job_files(spec, Path(out_dir), strict=not simulate)
    if simulate:
        return {"dry_run": True, "jid": None, "files": files}
    try:
        result = call("spool", settings, user, timeout=_SPOOL_TIMEOUT_S, alf_path=files["alf"])
    except BridgeTimeoutError as exc:
        # The engine may have accepted it anyway: a blind retry would spool the job twice.
        message = f"{exc}. Le job est peut-être parti : vérifier l'onglet Jobs avant de relancer"
        raise BridgeTimeoutError(message) from None
    return {"dry_run": False, "jid": result.get("jid"), "files": files, "output": result.get("output", "")}


# ── Reads ───────────────────────────────────────────────────────────────────


def number(value: object) -> int:
    """A Tractor counter as an int, 0 when the bridge sent nothing or something unreadable."""
    if not value or not isinstance(value, int | float | str):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def job_state(job: JsonEntry) -> str:
    """One readable state per job, from Tractor's counters and timestamps."""
    if job.get("deletetime"):
        return "deleted"
    if job.get("pausetime"):
        return "paused"
    if number(job.get("numActive")) > 0:
        return "active"
    if number(job.get("numError")) > 0:
        return "error"
    total = number(job.get("numTasks"))
    if total and number(job.get("numDone")) >= total:
        return "done"
    return "waiting"


def job_percent(job: JsonEntry) -> int:
    """Done tasks plus the progress of the running ones (husk -Va1 -> ALF_PROGRESS), 0-100."""
    total = number(job.get("numTasks"))
    if total <= 0:
        return 0
    try:
        active = float(job.get("activeProgress") or 0)
    except (TypeError, ValueError):
        active = 0.0
    return max(0, min(100, int((number(job.get("numDone")) * 100 + active) / total)))


def _normalize(job: JsonEntry) -> JsonEntry:
    raw = job.get("metadata")
    if isinstance(raw, dict):
        meta = cast("JsonEntry", raw)
    else:
        try:
            parsed: object = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            parsed = {}
        meta = cast("JsonEntry", parsed) if isinstance(parsed, dict) else {}
    # Every job is owned by the shared Windows login: the FLUX user lives in the metadata.
    return {**job, "metadata": meta, "flux_user": str(meta.get("user") or ""),
            "state": job_state(job), "percent": job_percent(job)}  # fmt: skip


def jobs(
    settings: JsonEntry,
    user: str,
    *,
    mine: bool = False,
    project: str | None = None,
    days: int = 30,
    archive: bool = False,
) -> JsonEntry:
    """Every Tractor job of the last `days` days, any state (what the Dashboard shows)."""
    if _reads_off(settings):
        return {"jobs": [], "dry_run": True}
    result = call("jobs", settings, user, project=project, days=days, archive=archive)
    found: list[JsonEntry] = []
    for job in result.get("jobs", []):
        if isinstance(job, dict):
            found.append(_normalize(cast("JsonEntry", job)))
    if mine:
        found = [job for job in found if job["flux_user"] == user]
    return {"jobs": found, "dry_run": settings.get("dry_run") is True}


def tasks(settings: JsonEntry, user: str, jid: int) -> JsonEntry:
    """The tasks of one job."""
    if _reads_off(settings):
        return {"tasks": [], "dry_run": True}
    return call("tasks", settings, user, jid=jid)


def task_log(settings: JsonEntry, user: str, jid: int, tid: int) -> JsonEntry:
    """The log of one task."""
    if not _is_int(tid):
        raise BridgeError("Tractor : log demande un numéro de tâche (tid entier)")
    if _reads_off(settings):
        return {"log": "", "dry_run": True}
    return call("log", settings, user, jid=jid, tid=tid)


def exit_codes(settings: JsonEntry, user: str, jids: list[object]) -> list[JsonEntry]:
    """Non-zero exit codes of these jobs' executions (read only): [{jid, tid, cid, rcode, stoptime, program}]."""
    wanted = [jid for jid in jids if _is_int(jid)][:50]
    if not wanted or _reads_off(settings):
        return []
    found: list[object] = call("exit_codes", settings, user, jids=wanted).get("invocations") or []
    rows = [cast("JsonEntry", row) for row in found if isinstance(row, dict)]
    coded: list[JsonEntry] = []
    for row in rows:
        if _is_int(row.get("rcode")):
            coded.append(row)
    return coded


def blades(settings: JsonEntry, user: str) -> JsonEntry:
    """Every blade of the farm and the active chunks per project."""
    if _reads_off(settings):
        return {"blades": [], "active_by_project": {}, "dry_run": True}
    return call("blades", settings, user)


def trace(settings: JsonEntry, user: str, jid: int) -> JsonEntry:
    """Read only, any job: the engine's dispatch trace for it."""
    if _reads_off(settings):
        return {"trace": "", "dry_run": True}
    return call("trace", settings, user, jid=jid)


# ── Actions (never in simulation, only on the user's own FLUX jobs) ───────────


def job_action(verb: str, settings: JsonEntry, user: str, jid: int, value: int | None = None) -> JsonEntry:
    """One of JOB_ACTIONS (or "priority") on a FLUX job of this user (dry run and anonymous refused)."""
    if verb not in (*JOB_ACTIONS, "priority"):
        raise BridgeError(f"Action inconnue : {verb}")
    _check_can_act(settings, user)
    # FLUX logs in as an engine admin: only act on jobs this FLUX user spooled (2026-10-22).
    # A restore looks in the archive (an archived job is not in the live list).
    listing: list[object] = call("jobs", settings, user, jid=jid, archive=verb == "restore").get("jobs") or []
    rows = [cast("JsonEntry", job) for job in listing if isinstance(job, dict)]
    found = [job for job in rows if job.get("jid") == jid]
    if not found or not user or _normalize(found[0])["flux_user"] != user:
        raise BridgeError("Action refusée : ce job n'a pas été lancé par vous depuis FLUX")
    extra = {} if value is None else {"value": value}
    return call(verb, settings, user, jid=jid, **extra)


def kill(settings: JsonEntry, user: str, jid: int) -> JsonEntry:
    """Kill one FLUX job of this user."""
    return job_action("kill", settings, user, jid)


def set_priority(settings: JsonEntry, user: str, jid: int, value: int) -> JsonEntry:
    """Priority of one FLUX job of this user (tq chpri). Higher = dispatched first, within the team's Share."""
    if not _is_int(value) or not 1 <= value <= 10000:
        raise BridgeError("Tractor : priorité entre 1 et 10000")
    return job_action("priority", settings, user, jid, value)


def reload_limits(settings: JsonEntry, user: str) -> JsonEntry:
    """The engine rereads limits.config. Only from the locked environment screen."""
    _check_can_act(settings, user)
    return call("reload_limits", settings, user)


def set_maxactive(settings: JsonEntry, user: str, jid: int, value: int) -> JsonEntry:
    """Team cap balancing. The caller only passes FLUX jobs of its own team."""
    if settings.get("dry_run") is True:
        raise BridgeError(_SIMULATION_MSG)
    if not _is_int(value) or value < 0:
        raise BridgeError("Tractor : maxactive demande un entier >= 0")
    return call("maxactive", settings, user, jid=jid, value=value)


def _check_can_act(settings: JsonEntry, user: str) -> None:
    if settings.get("dry_run") is True:
        raise BridgeError(_SIMULATION_MSG)
    if user in ANONYMOUS_USERS:
        raise BridgeError(_ANONYMOUS_MSG)
