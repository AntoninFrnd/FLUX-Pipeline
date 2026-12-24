"""Farm render routes (ADR 0015): Tractor submission, jobs, farm occupation, team and studio settings.

The Tractor API is never imported here: the flux_render brick (features.render.api) runs the external Python 2.7
bridge. Rendered images never go through this API (the UI opens the folder). render.json dry_run = true (opt-in
simulation): .alf + .json are written, nothing is spooled; the default is the real farm. Studio values (engine,
blade paths, tags, rooms) come from the studio environment file linked from config/studio.json, never from here.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from core import config, paths, studio_config
from core.publish_store import usd_pointer
from fastapi import APIRouter, HTTPException
from features.publisher import api as publisher_api
from features.render import api as render_api
from features.roles import api as roles_api
from flux_runtime.json_files import read_json, write_json
from flux_runtime.logs import get_logger
from pydantic import BaseModel
from utils import project_utils

log = get_logger(__name__)
router = APIRouter()

# jid -> {project, title, output, user} of jobs seen running, to notify their end (process memory).
_running: dict[int, dict[str, Any]] = {}


def _ensure_project(project: str) -> Path:
    if not project_utils.project_exists(project):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")
    return Path(project_utils.get_project_path(project))


def _user() -> str:
    return config.get_current_user() or "unknown"


def _bridge_error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=502, detail=str(exc))


def _settings(project: str) -> dict[str, Any]:
    # The values are checked by the brick when they are written: the routes read them as they come.
    return render_api.effective_render_settings(project)


def _require(project: str, action: str) -> None:
    """Project role check (lead / supervisor for these actions): HTTP 403 with the readable reason."""
    try:
        roles_api.require(project, action)
    except roles_api.RoleError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


# ── settings ────────────────────────────────────────────────────────────────


@router.get("/settings", response_model=None)
def get_settings(project: str) -> dict[str, Any]:
    _ensure_project(project)
    settings = _settings(project)
    shares = render_api.engine_config.fetch_shares(settings["engine"])
    tag, default_share = settings["render_tag"], settings["default_share"]
    # Teams of the farm (engine limits.config, read only): Tractor shares the farm between them.
    return {
        "settings": settings,
        "warning": render_api.team_rules.priority_warning(settings),
        "user": _user(),
        "farm_teams": render_api.limits_config.teams(shares, tag, default_share),
        # {team: {nominal, cap}} of FLUX's commands (render tag), default share = every other project. None = unknown.
        "farm_shares": (shares or {}).get(tag),
        "default_share": default_share,
        "team_warning": render_api.limits_config.team_warning(settings["tractor_project"], shares, tag, default_share),
    }


# ── farm environment: the engine's limits.config ──
# Role lead or supervisor on the project (project_roles "farm_env") + the "Understand" phrase.


class EnvUnlock(BaseModel):
    phrase: str = ""


class EnvShares(EnvUnlock):
    teams: dict[str, Any]  # {team: {"nominal": 0..1, "cap": 0..1}}


@router.post("/env/state", response_model=None)
def env_state(project: str, body: EnvUnlock) -> dict[str, Any]:
    """Shares as the engine serves them, and whether the configured folder holds that same file."""
    _ensure_project(project)
    _require(project, "farm_env")
    try:
        render_api.limits_config.check_unlock(body.phrase)
    except render_api.limits_config.LimitsError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    settings = _settings(project)
    served = render_api.engine_config.engine_text(settings["engine"])
    out = {
        "engine": settings["engine"],
        "config_dir": settings["engine_config_dir"],
        "engine_shares": render_api.limits_config.parse_shares(served) if served else None,
        "folder_ok": False,
        "folder_error": None,
    }
    try:
        _path, text = render_api.engine_config.read_local(settings["engine_config_dir"])
        out["folder_ok"] = served is not None and render_api.limits_config.same_text(served, text)
        if not out["folder_ok"]:
            out["folder_error"] = (
                "Moteur injoignable"
                if served is None
                else "Ce dossier ne contient pas le limits.config que sert le moteur"
            )
    except (render_api.limits_config.LimitsError, OSError, UnicodeDecodeError) as exc:
        out["folder_error"] = str(exc)
    return out


@router.put("/env/shares", response_model=None)
def env_shares(project: str, body: EnvShares) -> dict[str, Any]:
    _ensure_project(project)
    _require(project, "farm_env")
    settings = _settings(project)
    if settings["dry_run"] is True:
        raise HTTPException(status_code=400, detail="Mode simulation : la config de la farm n'est jamais modifiée")
    try:
        out = render_api.engine_config.write_shares(
            settings["engine_config_dir"], settings["engine"], body.teams, body.phrase, settings["default_share"]
        )
    except render_api.limits_config.LimitsError as exc:
        raise HTTPException(status_code=403 if "verrouilles" in str(exc) else 400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Écriture impossible : {exc}") from exc
    log.warning("Farm limits.config Shares changed by %s (%s), backup %s", _user(), project, out["backup"])
    return out


@router.post("/env/reload", response_model=None)
def env_reload(project: str, body: EnvUnlock) -> dict[str, Any]:
    _ensure_project(project)
    _require(project, "farm_env")
    try:
        render_api.limits_config.check_unlock(body.phrase)
    except render_api.limits_config.LimitsError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    settings = _settings(project)
    try:
        out = render_api.tractor_bridge.reload_limits(settings, _user())
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc
    log.warning("Farm limits.config reloaded by %s (%s)", _user(), project)
    return out


# ── last launch form of each artist (follows the artist from desk to desk: stored in the project) ──

_LAST_MAX_BYTES = 20_000


def _last_path(project: str, user: str) -> Path:
    kept: list[str] = []
    for character in user:
        if character.isalnum() or character in "_.-":
            kept.append(character)
    safe = "".join(kept) or "unknown"
    return Path(paths.get_project_render_path(project)).parent / "render_last" / f"{safe}.json"


@router.get("/last", response_model=None)
def get_last(project: str) -> dict[str, Any]:
    _ensure_project(project)
    data = read_json(_last_path(project, _user()))
    return {"last": data if isinstance(data, dict) else {}}


@router.put("/last", response_model=None)
def put_last(project: str, last: dict[str, Any]) -> dict[str, Any]:
    _ensure_project(project)
    if len(json.dumps(last)) > _LAST_MAX_BYTES:
        raise HTTPException(status_code=400, detail="Dernière saisie trop grande")
    target = _last_path(project, _user())
    target.parent.mkdir(parents=True, exist_ok=True)
    if not write_json(target, last):
        raise HTTPException(status_code=500, detail="Dernière saisie non enregistrée")
    return {"ok": True}


@router.put("/settings", response_model=None)
def put_settings(project: str, patch: dict[str, Any]) -> dict[str, Any]:
    _ensure_project(project)
    _require(project, "render_settings")
    try:
        render_api.write_render_settings(project, patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_settings(project)


# ── shots ───────────────────────────────────────────────────────────────────


@router.get("/shots", response_model=None)
def shots(project: str) -> dict[str, Any]:
    """Shots with their frame range, to pre-fill the submit form."""
    from features.usd import api as usd_api  # noqa: PLC0415 - loads pxr

    root = _ensure_project(project)
    out: list[dict[str, Any]] = []
    for (seq, shot), planned in usd_api.read_frame_ranges(root).items():
        try:
            stage = usd_api.shot_live_file(root, seq, shot)
        except ValueError:  # Not in the tokens of the project yet: it has no folder.
            continue
        rng = planned
        if not rng and stage.is_file():
            rng = _usd_range(stage)
        out.append(
            {
                "seq": seq,
                "shot": shot,
                "frame_start": rng[0] if rng else None,
                "frame_end": rng[1] if rng else None,
                "has_stage": stage.is_file(),
            }
        )
    return {"shots": out}


def _usd_range(path: Path) -> tuple[int, int] | None:
    """Frame range authored on the root layer (startTimeCode / endTimeCode), if any."""
    try:
        info = usd_pointer.read_usd_root_info(path)
    except Exception as exc:  # noqa: BLE001 - unreadable USD: the user types the range
        log.warning("Frame range unreadable on %s: %s", path, exc)
        return None
    if "startTimeCode" in info and "endTimeCode" in info:
        return int(float(info["startTimeCode"])), int(float(info["endTimeCode"]))
    return None


@router.get("/usd_range", response_model=None)
def usd_range(project: str, path: str) -> dict[str, Any]:
    """Frame range of a published USD, to pre-fill the submit form."""
    _ensure_project(project)
    usd = Path(path)
    if not usd.is_file():
        raise HTTPException(status_code=404, detail=f"USD introuvable : {usd}")
    rng = _usd_range(usd)
    return {"frame_start": rng[0] if rng else None, "frame_end": rng[1] if rng else None}


# ── submit ──────────────────────────────────────────────────────────────────


class SubmitBody(BaseModel):
    project: str
    seq: str | None = None
    shot: str | None = None
    usd_path: str | None = None  # a published USD instead of a shot
    frame_start: int | None = None
    frame_end: int | None = None
    renderer: str | None = None
    freeze: bool | None = None
    chunk_size: int | None = None
    start_at: str | None = None  # "YYYY-MM-DDTHH:MM": Tractor holds the job until then
    freeze_when: str | None = None  # scheduled job: "start" (on the blade) | "submit", None = team default
    hosts: list[str] = []  # only these machines (empty = any)
    groups: list[str] = []  # team groups (render.json host_groups) or rooms (ROOM17)
    share_percent: int | None = None  # % of the farm for this job, None = team default
    share_of: str | None = None  # "alive" | "free"
    priority: int | None = None  # this job only, None = team default (higher = dispatched first)
    denoise: bool = False  # RenderMan denoise_batch after the render, same job
    denoise_crossframe: bool | None = None  # None = team default
    prepare_only: bool = False  # write the job for the farm, the artist sends it from Tractor


# ── farm snapshot (shared by /farm, /submit and the team balancer) ──────────

_SNAPSHOT_TTL = 20.0
_snapshot: dict[str, Any] = {}


def _farm_snapshot(settings: dict[str, Any], user: str) -> dict[str, Any]:
    """Classified blades, counts and rooms. Cached a few seconds: one engine query per poll at most."""
    key = (settings.get("engine") or "") + "|" + (settings.get("room_pattern") or "")
    cached = _snapshot.get(key)
    if cached and time.time() - cached["at"] < _SNAPSHOT_TTL:
        return cached["data"]
    raw = render_api.tractor_bridge.blades(settings, user)
    blades = render_api.farm_targets.classify(raw.get("blades", []), room_pattern=settings.get("room_pattern") or "")
    data = {
        "blades": blades,
        "counts": render_api.farm_targets.counts(blades),
        "rooms": render_api.farm_targets.rooms(blades),
        "active_by_project": raw.get("active_by_project", {}),
        "dry_run": raw.get("dry_run", False),
    }
    _snapshot[key] = {"at": time.time(), "data": data}
    return data


def _min_cap(*caps: int) -> int:
    real = [c for c in caps if c > 0]
    return min(real) if real else 0


def _targeting(body: SubmitBody, settings: dict[str, Any], renderer: str, user: str) -> tuple[str, int, int, list[str]]:
    """(service expression, job maxactive, own cap, notes) from the form and the team settings."""
    base = settings["service_karma"] if renderer == "karma" else settings["service_renderman"]
    notes: list[str] = []
    share = {**settings["job_share"]}
    if body.share_percent is not None:
        share["percent"] = body.share_percent
    if body.share_of:
        share["of"] = body.share_of
    snap = None
    if body.groups or share["percent"]:
        try:
            snap = _farm_snapshot(settings, user)
        except render_api.tractor_bridge.BridgeError as exc:
            notes.append(f"État de la farm indisponible ({exc}) : pourcentages ignorés")
    rooms: dict[str, Any] = snap["rooms"] if snap else {}
    counts: dict[str, Any] = snap["counts"] if snap else {}
    try:
        include = render_api.farm_targets.resolve_hosts(body.hosts, body.groups, settings["host_groups"], rooms)
        service = render_api.farm_targets.service_expression(base, include, settings["exclude_hosts"])
        own = 0
        if snap:
            if not 0 <= int(share["percent"]) <= 100:
                raise ValueError("pourcentage entre 0 et 100")
            own = render_api.farm_targets.cap_from_percent(int(share["percent"]), share["of"], counts)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if (body.hosts or body.groups) and not include:
        raise HTTPException(status_code=400, detail="Aucune machine dans la sélection")
    own = _min_cap(settings["maxactive"], own)
    return service, own, own, notes


def _team_note(settings: dict[str, Any]) -> list[str]:
    note = render_api.limits_config.team_warning(
        settings["tractor_project"], render_api.engine_config.fetch_shares(settings["engine"])
    )
    return [note] if note else []


def _farm(path: Path | str, what: str, simulate: bool) -> str:
    unc = render_api.to_farm_path(path)
    if unc is None:
        if simulate:
            return str(path).replace("\\", "/")
        raise HTTPException(
            status_code=400,
            detail=(
                f"{what} est sur un disque local ({path}) : la farm ne le voit pas. "
                "Ouvrir le root FLUX par son chemin réseau (UNC ou lecteur réseau)."
            ),
        )
    return unc


def _submit(body: SubmitBody, user: str) -> dict[str, Any]:
    from features.usd import api as usd_api  # noqa: PLC0415 - loads pxr

    root = _ensure_project(body.project)
    settings = _settings(body.project)
    simulate = settings["dry_run"] is True
    if not simulate and user in render_api.tractor_bridge.ANONYMOUS_USERS:
        # Actions are allowed on a job only to the FLUX user written in it: an anonymous job would be everyone's.
        raise HTTPException(
            status_code=400, detail="Connecte-toi à FLUX (utilisateur) avant de lancer un rendu sur la farm"
        )
    do_freeze = settings["freeze_by_default"] if body.freeze is None else body.freeze
    renderer = body.renderer or settings["renderer"]
    if not renderer:
        raise HTTPException(
            status_code=400,
            detail="Choisir un moteur de rendu (karma ou renderman) : "
            "aucun par défaut dans les réglages ni l'environnement du studio",
        )
    freeze_when = body.freeze_when or settings["freeze_when"]
    if freeze_when not in render_api.team_rules.FREEZE_WHEN:
        raise HTTPException(status_code=400, detail=f"freeze_when inconnu : {freeze_when}")
    # Scheduled job: freeze on the blade when it starts (latest LIVE then), not now. Immediate: same thing, freeze now.
    at_start = do_freeze and bool(body.start_at) and freeze_when == "start"

    if not body.usd_path and not (body.seq and body.shot):
        raise HTTPException(status_code=400, detail="Choisir un shot ou un USD publié")
    frozen: dict[str, Any] = {}
    name = ""
    folder = Path()
    rng = None
    if body.usd_path:
        # A published USD, or a stage written by the Houdini HDA (with its shot).
        usd = Path(body.usd_path)
        if not usd.is_file():
            raise HTTPException(status_code=404, detail=f"USD introuvable : {usd}")
        frozen = render_api.freeze_usd(usd, freeze=do_freeze and not at_start)
        from flux_naming.naming import get_base_name  # noqa: PLC0415 - loaded on use

        name, folder, rng = get_base_name(usd.name), render_api.usd_render_folder(usd), _usd_range(usd)
    if body.seq and body.shot:
        seq, shot = body.seq, body.shot
        if not body.usd_path:
            try:
                if do_freeze and not at_start:
                    frozen = render_api.freeze_shot(root, seq, shot, user=user)
                else:
                    frozen = render_api.live_shot(root, seq, shot, user=user)
            except (FileNotFoundError, ValueError) as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            except usd_api.UsdFileError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        name = usd_api.render_name(root, seq, shot)
        folder = render_api.shot_render_folder(root, seq, shot)
        rng = usd_api.read_frame_ranges(root).get((seq, shot)) or rng or _usd_range(Path(frozen["usd"]))

    start = body.frame_start if body.frame_start is not None else (rng[0] if rng else None)
    end = body.frame_end if body.frame_end is not None else (rng[1] if rng else None)
    if start is None or end is None:
        raise HTTPException(status_code=400, detail="Plage de frames inconnue : la saisir")

    # Published shot: its render layer's settings. A stage from the HDA keeps Houdini's.
    render_settings = ""
    if not body.usd_path:
        render_settings = usd_api.farm_settings(Path(frozen["usd"]), renderer)
    priority = settings["priority"] if body.priority is None else body.priority
    if not isinstance(priority, int) or not 1 <= priority <= 10000:
        raise HTTPException(status_code=400, detail="Priorité entre 1 et 10000")
    if body.denoise and renderer != "renderman":
        raise HTTPException(
            status_code=400, detail="Denoise après rendu : RenderMan seulement (Karma : denoiser dans ses réglages)"
        )
    try:
        if body.denoise:
            render_api.team_rules.require_denoise(settings)
        if at_start:
            render_api.team_rules.require_houdini(settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    service, maxactive, own_cap, notes = _targeting(body, settings, renderer, user)
    if body.denoise and render_settings:
        # The generated render layer has the beauty only, not RenderMan's denoise AOVs.
        notes.append(
            "Denoise : le stage publié n'a que la beauté (pas les AOV de denoise RenderMan), "
            "le denoise risque d'échouer. Lancer depuis Houdini (Entrée LOP) avec les AOV de denoise."
        )
    out_dir = render_api.reserve_render_dir(folder)
    render_usd = _farm(frozen["usd"], "Le USD", simulate)
    freeze_at_start: dict[str, Any] = {}
    if at_start:
        # The blade writes <name>_frozen.usda in _job, the chunks render it.
        script = render_api.copy_freeze_script(out_dir / "_job")
        freeze_at_start = {
            "freeze_source": render_usd,
            "freeze_script": _farm(script, "Le script de gel", simulate),
            "freeze_python": settings["blade_tractor_python"],
            "freeze_houdini": settings["houdini_path"],
        }
        render_usd = _farm(out_dir / "_job" / f"{name}_frozen.usda", "Le dossier de rendu", simulate)
    spec = render_api.RenderJobSpec(
        title=f"{body.project} {name} {out_dir.name}",
        project=settings["tractor_project"],
        user=user,
        usd_path=render_usd,
        render_settings=render_settings,
        **freeze_at_start,
        denoise=body.denoise,
        denoise_exe=settings["denoise_path"],
        denoise_tag=settings["denoise_tag"],
        forbid_drive_letters=settings["forbid_drive_letters"],
        denoise_crossframe=settings["denoise_crossframe"]
        if body.denoise_crossframe is None
        else body.denoise_crossframe,
        output_pattern=_farm(out_dir / f"{name}.$F4.exr", "Le dossier de rendu", simulate),
        frame_start=start,
        frame_end=end,
        renderer=renderer,
        chunk_size=body.chunk_size or settings["chunk_size"],
        priority=priority,
        maxactive=maxactive,
        service=service,
        envkeys=settings["envkeys"],
        husk=settings["husk_path"],
        max_task_minutes=settings["max_task_minutes"],
        retry_exit_codes=settings["retry_exit_codes"],
        start_after=body.start_at or "",
        metadata={
            "flux_project": body.project,
            "entity": name,
            "user": user,
            "cap": str(own_cap),
            "output": _farm(out_dir, "Le dossier de rendu", simulate),
            "frozen": "start" if at_start else ("1" if frozen["frozen"] else "0"),
        },
    )
    try:
        if body.prepare_only:
            files = render_api.tractor_bridge.write_job_files(spec, out_dir / "_job", strict=not simulate)
            result: dict[str, Any] = {"dry_run": simulate, "jid": None, "files": files}
        else:
            result = render_api.tractor_bridge.spool(spec, settings, user, out_dir / "_job")
    except render_api.JobValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc
    if result.get("jid") is not None:
        _running[int(result["jid"])] = {
            "project": body.project,
            "title": spec.title,
            "output": str(out_dir),
            "user": user,
            "seen": time.time(),
        }
    log.info(
        "Render %s %s (%s) -> %s",
        "prepared" if body.prepare_only else "simulated" if result["dry_run"] else "spooled",
        spec.title,
        renderer,
        result.get("jid"),
    )
    return {
        **result,
        "title": spec.title,
        "output": str(out_dir),
        "usd": spec.usd_path if at_start else frozen["usd"],
        "frozen": frozen["frozen"] or at_start,
        "freeze_when": "start" if at_start else "submit",
        "frames": [start, end],
        "start_at": spec.start_after,
        "denoise": str(out_dir / render_api.DENOISE_DIR) if spec.denoise else None,
        "service": service,
        "maxactive": maxactive,
        "warnings": frozen["warnings"] + notes + _team_note(settings),
        "priority": priority,
        "priority_warning": render_api.team_rules.priority_warning({**settings, "priority": priority}),
    }


_SUBMIT_LOCK = threading.Lock()
_SUBMIT_WINDOW_S = 600
_SUBMIT_MAX = 10  # per backend and per 10 minutes: never flood the engine
_submits: list[float] = []


def _guarded_submit(
    body: BaseModel, user: str, run: Callable[[Any, str], dict[str, Any]] | None = None
) -> dict[str, Any]:
    """One submit at a time per backend, and a rate cap (a double click or a loop never floods the farm).
    run: the submit to guard (render by default, or the denoise of a rendered sequence)."""
    if not _SUBMIT_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="Un lancement est déjà en cours, attendre la fin")
    try:
        now = time.time()
        _submits[:] = [t for t in _submits if now - t < _SUBMIT_WINDOW_S]
        if len(_submits) >= _SUBMIT_MAX:
            raise HTTPException(
                status_code=429,
                detail=(f"Trop de lancements ({_SUBMIT_MAX} en {_SUBMIT_WINDOW_S // 60} min) : attendre un peu"),
            )
        result = (run or cast("Callable[[Any, str], dict[str, Any]]", _submit))(body, user)
        if not result.get("dry_run"):
            _submits.append(now)
        return result
    finally:
        _SUBMIT_LOCK.release()


@router.post("/submit", response_model=None)
async def submit(body: SubmitBody) -> dict[str, Any]:
    # Freezing writes a stage version and audits USD dependencies: off the event loop.
    return await asyncio.to_thread(_guarded_submit, body, _user())


# ── denoise of an already rendered sequence ─────────────────


class DenoiseBody(BaseModel):
    project: str
    path: str  # one frame, a pattern (####, $F4) or the folder of the sequence
    frame_start: int | None = None  # None = first frame found
    frame_end: int | None = None
    crossframe: bool | None = None  # None = team default
    priority: int | None = None
    chunk_size: int | None = None


def _denoise_sequence(body: DenoiseBody, user: str) -> dict[str, Any]:
    _ensure_project(body.project)
    settings = _settings(body.project)
    simulate = settings["dry_run"] is True
    if not simulate and user in render_api.tractor_bridge.ANONYMOUS_USERS:
        raise HTTPException(
            status_code=400, detail="Connecte-toi à FLUX (utilisateur) avant de lancer un denoise sur la farm"
        )
    try:
        render_api.team_rules.require_denoise(settings)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        seq = cast("dict[str, Any]", render_api.image_sequence.find(body.path))
    except render_api.image_sequence.SequenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    start = seq["first"] if body.frame_start is None else body.frame_start
    end = seq["last"] if body.frame_end is None else body.frame_end
    if start > end or start < seq["first"] or end > seq["last"]:
        raise HTTPException(
            status_code=400, detail=f"Plage {start}-{end} hors de la séquence ({seq['first']}-{seq['last']})"
        )
    holes = [f for f in seq["missing"] if start <= f <= end]
    if holes:
        shown = ", ".join(str(f) for f in holes[:10]) + (" ..." if len(holes) > 10 else "")
        raise HTTPException(status_code=400, detail=f"Images manquantes dans la séquence : {shown}")
    priority = settings["priority"] if body.priority is None else body.priority
    if not isinstance(priority, int) or not 1 <= priority <= 10000:
        raise HTTPException(status_code=400, detail="Priorité entre 1 et 10000")
    folder = seq["folder"]
    try:
        service = render_api.farm_targets.service_expression(
            settings["service_renderman"], [], settings["exclude_hosts"]
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    out = folder / render_api.DENOISE_DIR
    stem = seq["pattern"].split("$F")[0].rstrip("._") or folder.name
    spec = render_api.RenderJobSpec(
        title=f"{body.project} denoise {stem} {folder.name}",
        project=settings["tractor_project"],
        user=user,
        usd_path="",
        output_pattern=_farm(folder, "La séquence", simulate) + "/" + seq["pattern"],
        frame_start=start,
        frame_end=end,
        renderer="renderman",
        chunk_size=body.chunk_size or settings["chunk_size"],
        priority=priority,
        service=service,
        envkeys=settings["envkeys"],
        denoise_only=True,
        denoise_exe=settings["denoise_path"],
        denoise_tag=settings["denoise_tag"],
        forbid_drive_letters=settings["forbid_drive_letters"],
        denoise_crossframe=settings["denoise_crossframe"] if body.crossframe is None else body.crossframe,
        metadata={
            "flux_project": body.project,
            "entity": stem,
            "user": user,
            "kind": "denoise",
            "output": _farm(out, "Le dossier denoised", simulate),
        },
    )
    try:
        result = render_api.tractor_bridge.spool(spec, settings, user, out / "_job")
    except render_api.JobValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc
    if result.get("jid") is not None:
        _running[int(result["jid"])] = {
            "project": body.project,
            "title": spec.title,
            "output": str(out),
            "user": user,
            "seen": time.time(),
        }
    log.info("Denoise %s %s -> %s", "simulated" if result["dry_run"] else "spooled", spec.title, result.get("jid"))
    return {
        **result,
        "title": spec.title,
        "output": str(out),
        "frames": [start, end],
        "count": end - start + 1,
        "pattern": seq["pattern"],
        "warnings": _team_note(settings),
        "priority_warning": render_api.team_rules.priority_warning({**settings, "priority": priority}),
    }


@router.post("/denoise", response_model=None)
async def denoise(body: DenoiseBody) -> dict[str, Any]:
    return await asyncio.to_thread(_guarded_submit, body, _user(), _denoise_sequence)


# ── publish of rendered images, whoever sent the job ───────


class PublishBody(BaseModel):
    project: str
    path: str  # one image, a pattern (####, $F4) or the folder of the sequence
    seq: str = ""  # empty = the shot whose render folder holds the images
    shot: str = ""
    note: str = ""


@router.post("/publish", response_model=None)
def publish_render(body: PublishBody) -> dict[str, Any]:
    """The images become the newest version of the shot, where they are or copied under its name."""
    from features.usd import api as usd_api  # noqa: PLC0415 - loads pxr

    root = _ensure_project(body.project)
    try:
        found = cast("dict[str, Any]", render_api.image_sequence.find(body.path))
    except render_api.image_sequence.SequenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if found["missing"]:
        shown = ", ".join(str(frame) for frame in found["missing"][:10])
        raise HTTPException(status_code=400, detail=f"Images manquantes, rien n'est publié : {shown}")

    ranges = usd_api.read_frame_ranges(root)
    seq, shot = (
        (body.seq, body.shot) if body.seq and body.shot else _shot_rendering_in(root, list(ranges), found["folder"])
    )
    try:
        base = usd_api.render_name(root, seq, shot)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    frames = publisher_api.RenderedFrames(found["folder"], found["pattern"], found["first"], found["last"])
    target = publisher_api.FramesTarget(body.project, render_api.shot_render_folder(root, seq, shot), base)
    try:
        version = publisher_api.publish_frames(frames, target, body.note, _user())
    except publisher_api.PublishError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return {
        "version": version,
        "seq": seq,
        "shot": shot,
        "output": str(target.folder / version),
        "frames": [frames.first, frames.last],
        "warnings": _short_of_the_shot(frames, ranges.get((seq, shot))),
    }


def _shot_rendering_in(root: Path, shots: list[tuple[str, str]], folder: Path) -> tuple[str, str]:
    """The shot that keeps its renders in the parent of *folder*. A job of Tractor names its folder by network path."""
    for seq, shot in shots:
        versions = render_api.shot_render_folder(root, seq, shot)
        if versions.is_dir() and versions.samefile(folder.parent):
            return seq, shot
    raise HTTPException(status_code=400, detail="Ces images ne sont dans aucun plan : choisir le plan")


def _short_of_the_shot(frames: publisher_api.RenderedFrames, planned: tuple[int, int] | None) -> list[str]:
    if planned is None or (frames.first <= planned[0] and frames.last >= planned[1]):
        return []
    return [f"Images {frames.first}-{frames.last}, mais le plan va de {planned[0]} à {planned[1]}"]


# ── follow-up ───────────────────────────────────────────────────────────────

_FINAL_STATES = ("done", "error", "deleted")


def _notify_finished(jobs: list[dict[str, Any]], user: str) -> list[dict[str, Any]]:
    """The user's jobs seen running that reached a final state (or left the list): log them once."""
    by_jid = {j.get("jid"): j for j in jobs}
    for j in jobs:
        if (
            isinstance(j.get("jid"), int)
            and j["jid"] not in _running
            and j.get("flux_user") == user
            and j.get("state") not in _FINAL_STATES
        ):
            _running[j["jid"]] = {
                "project": "",
                "title": j.get("title") or "",
                "output": "",
                "user": user,
                "seen": time.time(),
            }
    finished: list[dict[str, Any]] = []
    ended: list[int] = []
    for jid, info in _running.items():
        if info["user"] == user and (jid not in by_jid or by_jid[jid].get("state") in _FINAL_STATES):
            ended.append(jid)
    for jid in ended:
        info = _running.pop(jid)
        finished.append({"jid": jid, **info})
        try:
            from features.activity.api import log_event  # noqa: PLC0415 - loaded on use

            log_event(user, "render", info["project"], info["title"], dest_folder=info["output"] or None)
        except Exception as exc:  # noqa: BLE001 - a notification never fails the poll
            log.warning("Render notification failed: %s", exc)
    return finished


_SCOPES = ("all", "team", "mine")


def _jobs(project: str, scope: str, days: int, user: str) -> dict[str, Any]:
    """Every Tractor job (all states, all owners) like the Dashboard; the UI filters further."""
    _ensure_project(project)
    if scope not in _SCOPES:
        raise HTTPException(status_code=400, detail=f"Filtre inconnu : {scope}")
    settings = _settings(project)
    try:
        out = render_api.tractor_bridge.jobs(
            settings,
            user,
            mine=(scope == "mine"),
            days=max(1, min(days, 365)),
            project=settings["tractor_project"] if scope == "team" else None,
        )
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc
    # A team-filtered list can miss a running job of the user: notify only on the full list.
    full = scope != "team" and render_api.tractor_bridge.is_configured(settings)
    out["finished"] = _notify_finished(out.get("jobs", []), user) if full else []
    out["tractor_project"] = settings["tractor_project"]
    _record_exit_codes(project, settings, user, out.get("jobs", []))
    return out


_CODES_EVERY_S = 60.0
_codes_at: dict[str, float] = {}


def _record_exit_codes(
    project: str, settings: dict[str, Any], user: str, jobs: list[dict[str, Any]], force: bool = False
) -> None:
    """Keep the exit codes of the team's failed FLUX renders (one engine read per minute at most, never fails)."""
    if not force and time.time() - _codes_at.get(project, 0.0) < _CODES_EVERY_S:
        return
    try:
        todo = render_api.exit_code_log.jobs_to_check(
            render_api.exit_codes_path(project), project, jobs, settings["tractor_project"]
        )
        if not todo:
            return
        _codes_at[project] = time.time()
        found = render_api.tractor_bridge.exit_codes(settings, user, [j["jid"] for j in todo])
        render_api.exit_code_log.record(render_api.exit_codes_path(project), todo, found)
    except Exception as exc:  # noqa: BLE001 - a side record never fails the poll
        log.warning("Render exit codes not recorded: %s", exc)


def _exit_codes(project: str, user: str) -> dict[str, Any]:
    _ensure_project(project)
    settings = _settings(project)
    warning = None
    try:
        listing = render_api.tractor_bridge.jobs(settings, user, days=90, project=settings["tractor_project"])
        _record_exit_codes(project, settings, user, listing.get("jobs", []), force=True)
    except render_api.tractor_bridge.BridgeError as exc:
        warning = f"Farm indisponible ({exc}) : codes déjà enregistrés seulement"
    return {
        "codes": render_api.exit_code_log.suggestions(
            render_api.exit_codes_path(project), settings["retry_exit_codes"]
        ),
        "warning": warning,
    }


@router.get("/exit_codes", response_model=None)
async def get_exit_codes(project: str) -> dict[str, Any]:
    return await asyncio.to_thread(_exit_codes, project, _user())


@router.get("/jobs", response_model=None)
async def jobs(project: str, scope: str = "all", days: int = 30) -> dict[str, Any]:
    return await asyncio.to_thread(_jobs, project, scope, days, _user())


def _tasks(project: str, jid: int, user: str) -> dict[str, Any]:
    _ensure_project(project)
    settings = _settings(project)
    try:
        return render_api.tractor_bridge.tasks(settings, user, jid)
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc


@router.get("/jobs/{jid}/tasks", response_model=None)
async def job_tasks(jid: int, project: str) -> dict[str, Any]:
    return await asyncio.to_thread(_tasks, project, jid, _user())


def _task_log(project: str, jid: int, tid: int, user: str) -> dict[str, Any]:
    _ensure_project(project)
    settings = _settings(project)
    try:
        return render_api.tractor_bridge.task_log(settings, user, jid, tid)
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc


@router.get("/jobs/{jid}/tasks/{tid}/log", response_model=None)
async def job_task_log(jid: int, tid: int, project: str) -> dict[str, Any]:
    return await asyncio.to_thread(_task_log, project, jid, tid, _user())


# No FLUX team cap any more: the school's Shares (engine limits.config) share the farm,
# FLUX never rewrites a job's maxactive. render.json may still hold "team_cap": read, never applied.


def _farm_state(project: str, user: str) -> dict[str, Any]:
    _ensure_project(project)
    settings = _settings(project)
    try:
        out = dict(_farm_snapshot(settings, user))
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc
    out["schedule"] = settings["schedule"]
    out["tractor_project"] = settings["tractor_project"]
    out["host_groups"] = settings["host_groups"]
    out["exclude_hosts"] = settings["exclude_hosts"]
    out["host_targeting_verified"] = True  # validated on a real farm
    return out


@router.get("/farm", response_model=None)
async def farm(project: str) -> dict[str, Any]:
    return await asyncio.to_thread(_farm_state, project, _user())


def _tractor_projects(project: str, user: str) -> dict[str, Any]:
    """Tractor projects (teams) seen on the engine in the last 90 days, most used first, to pre-fill the setting."""
    _ensure_project(project)
    settings = _settings(project)
    try:
        listing = render_api.tractor_bridge.jobs(settings, user, days=90)
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc
    seen: dict[str, int] = {}
    for j in listing.get("jobs", []):
        named: list[Any] = j.get("projects") or []
        for p in named:
            if isinstance(p, str) and p.strip():
                seen[p] = seen.get(p, 0) + 1
    names = sorted(seen, key=lambda p: (-seen[p], p))
    return {"projects": [{"name": p, "jobs": seen[p]} for p in names], "current": settings["tractor_project"]}


@router.get("/tractor_projects", response_model=None)
async def tractor_projects(project: str) -> dict[str, Any]:
    return await asyncio.to_thread(_tractor_projects, project, _user())


def _action(project: str, jid: int, action: str, user: str) -> dict[str, Any]:
    _ensure_project(project)
    settings = _settings(project)
    try:
        return render_api.tractor_bridge.job_action(action, settings, user, jid)
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc


class PriorityBody(BaseModel):
    priority: int


def _set_priority(project: str, jid: int, value: int, user: str) -> dict[str, Any]:
    _ensure_project(project)
    settings = _settings(project)
    try:
        out = render_api.tractor_bridge.set_priority(settings, user, jid, value)
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc
    return {**out, "priority_warning": render_api.team_rules.priority_warning({**settings, "priority": value})}


# Declared before /jobs/{jid}/{action}: FastAPI matches routes in order.
@router.post("/jobs/{jid}/priority", response_model=None)
async def job_priority(jid: int, project: str, body: PriorityBody) -> dict[str, Any]:
    return await asyncio.to_thread(_set_priority, project, jid, body.priority, _user())


@router.post("/jobs/{jid}/{action}", response_model=None)
async def job_action(jid: int, action: str, project: str) -> dict[str, Any]:
    if action not in render_api.tractor_bridge.JOB_ACTIONS:
        raise HTTPException(status_code=400, detail=f"Action inconnue : {action}")
    return await asyncio.to_thread(_action, project, jid, action, _user())


def _trace(project: str, jid: int, user: str) -> dict[str, Any]:
    _ensure_project(project)
    settings = _settings(project)
    try:
        return render_api.tractor_bridge.trace(settings, user, jid)
    except render_api.tractor_bridge.BridgeError as exc:
        raise _bridge_error(exc) from exc


@router.get("/jobs/{jid}/trace", response_model=None)
async def job_trace(jid: int, project: str) -> dict[str, Any]:
    return await asyncio.to_thread(_trace, project, jid, _user())


# ── studio environment: the link in config/studio.json and the file it points to ──
# Role lead or supervisor ("project_settings") to change anything. Reading is open to the project.


class StudioEnvBody(BaseModel):
    name: str | None = None
    farm: dict[str, Any] | None = None


class StudioEnvLink(BaseModel):
    link: str = ""
    create: bool = False  # create the file (empty environment) when the link points to nothing yet


def _studio_env_state() -> dict[str, Any]:
    link = studio_config.read_studio()["environment"]
    path = studio_config.environment_path()
    env = render_api.read_environment(path)
    try:
        exists = bool(path and path.is_file())
    except OSError:
        exists = False
    return {
        "link": link,
        "path": str(path) if path else "",
        "exists": exists,
        "name": env["name"],
        "values": env["farm"],
        "defaults": render_api.FARM_DEFAULTS,
    }


@router.get("/studio-env", response_model=None)
def get_studio_env(project: str) -> dict[str, Any]:
    _ensure_project(project)
    return _studio_env_state()


@router.put("/studio-env", response_model=None)
def put_studio_env(project: str, body: StudioEnvBody) -> dict[str, Any]:
    _ensure_project(project)
    _require(project, "project_settings")
    patch = {k: v for k, v in (("name", body.name), ("farm", body.farm)) if v is not None}
    try:
        render_api.write_environment(patch)
    except render_api.StudioEnvError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log.warning("Studio environment changed by %s (%s)", _user(), project)
    _snapshot.clear()
    return _studio_env_state()


@router.put("/studio-env/link", response_model=None)
def put_studio_env_link(project: str, body: StudioEnvLink) -> dict[str, Any]:
    _ensure_project(project)
    _require(project, "project_settings")
    try:
        target = studio_config.resolve_link(body.link)
        if target is not None and not target.is_file():
            if not body.create:
                raise HTTPException(status_code=400, detail=f"Fichier d'environnement introuvable : {target}")
            if not write_json(target, render_api.STUDIO_ENV_DEFAULTS):
                raise HTTPException(status_code=400, detail=f"Creation impossible : {target}")
        studio_config.write_studio({"environment": body.link})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=f"Dossier FLUX_ROOT non configure : {exc}") from exc
    log.warning("Studio environment link changed by %s (%s)", _user(), project)
    _snapshot.clear()
    return _studio_env_state()
