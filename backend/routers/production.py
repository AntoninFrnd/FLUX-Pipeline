"""Production tab routes: the planning of a project (read, reconcile, save), its entities and their reference media."""

from __future__ import annotations

import asyncio
import copy
import mimetypes
import os
import re
import textwrap
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast

from core import config
from core.constants import JSON_MODIF_LOG
from core.json_repository import JsonFileRepository
from core.paths import get_project_path, get_project_production_path
from core.publish_store.modif_log import read_logs
from core.repository_factory import get_repository
from core.tokens_store import load_tokens, remove_token, save_tokens
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from features.accounts.api import alias_etag
from features.activity.api import get_all_events, log_event
from features.production import api as prod
from flux_naming.constants import LIVE_LABEL
from flux_naming.naming import build_asset_filename, build_shot_filename, get_base_name, strip_version
from flux_naming.tokens import default_task, ep_of_seq
from flux_runtime.logs import get_logger
from flux_runtime.pools import HEAVY
from pydantic import BaseModel
from utils import project_utils

from routers.activity import not_modified

log = get_logger(__name__)
router = APIRouter()


class ProductionPayload(BaseModel):
    production: dict[str, Any]
    # "production_version" of the GET (or previous PUT) this document comes from.
    base_version: str | None = None


# Activity action of a retake; the feed files every action that says "comment" under its Comments filter.
RETAKE_ACTION = "retake comment"
EXCERPT_MAX = 200


class CommentNotify(BaseModel):
    type: str
    name: str
    step: str
    task: str | None = None
    text: str | None = None
    retake: bool = False


def _excerpt(text: str | None) -> str:
    """The start of a comment on one line, for the Activity feed."""
    return textwrap.shorten(text or "", EXCERPT_MAX, placeholder="...")


def _ensure_project(project: str) -> None:
    if not project_utils.project_exists(project):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")


def _require_role(project: str, action: str) -> None:
    """403 when the active user's project role is too low."""
    from features.roles import api as roles_api  # noqa: PLC0415 - loaded on use

    try:
        roles_api.require(project, action)
    except roles_api.RoleError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


# In-process cache of parsed modif_logs.json, keyed by folder path → (mtime,
# logs). A modif log is only re-read from disk when its mtime changes (i.e. a
# new publish landed), so repeated production GETs cost a cheap stat() instead
# of an open+parse per folder. Survives across requests for the process life.
_MODIF_LOG_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def _cached_modif_logs(folder: Path) -> list[dict[str, Any]]:
    """Return a folder's modif-log entries (newest first), cached by mtime."""
    try:
        mtime = (folder / JSON_MODIF_LOG).stat().st_mtime
    except OSError:
        return []  # no modif log in this folder
    key = str(folder).lower()
    hit = _MODIF_LOG_CACHE.get(key)
    if hit is not None and hit[0] == mtime:
        return hit[1]
    logs = read_logs(folder)
    _MODIF_LOG_CACHE[key] = (mtime, logs)
    return logs


_VERSION_IN_FILE = re.compile(r"_(v\d{3,})(?=\.|$)")
_VERSION_FOLDER = re.compile(r"v\d{3,}")


def _logs_named(folder: Path, base: str) -> list[dict[str, Any]]:
    """Modif-log entries of *folder* about the file *base* or one of its suffixed names."""
    logs: list[dict[str, Any]] = []
    for entry in _cached_modif_logs(folder):
        name = str(entry.get("name", ""))
        if name == base or name.startswith(base + "_"):
            logs.append(entry)
    return logs


def _log_of_publish(logs: list[dict[str, Any]], event: dict[str, Any], version: str | None) -> dict[str, Any] | None:
    """The entry of the same version as the published file, else of the same minute as the event."""
    if version:
        for entry in logs:
            if entry.get("version") == version:
                return entry
    for entry in logs:
        if entry.get("date") == event.get("date") and entry.get("time") == event.get("time"):
            return entry
    return None


def _folder_in_project(event: dict[str, Any]) -> str:
    """Folder of a publish event relative to its project, "" when it has none."""
    dest = str(event.get("dest_folder") or "").replace("\\", "/").removeprefix("$FLUX/")
    parts = dest.split("/")
    if len(parts) >= 2 and parts[0].lower() == "dossier_projets":
        parts = parts[2:]  # drop DOSSIER_PROJETS/<project>
    return "/".join(parts).strip("/")


def _attach_publish_paths(project_path: Path, publishes_by_step: dict[str, list[dict[str, Any]]]) -> None:
    """Attach the published file as event["path"], project-relative (in place).

    The journal keeps the folder to open (often live/) and the versioned name: put together they name a file
    that does not exist. Left unset when the version is no longer on disk.
    """
    for bucket in publishes_by_step.values():
        for event in bucket:
            path = _published_file(project_path, event)
            if path is not None:
                event["path"] = path.relative_to(project_path).as_posix()


def _published_file(project_path: Path, event: dict[str, Any]) -> Path | None:
    """The file on disk of one publish event, or None."""
    inside = _folder_in_project(event)
    name = str(event.get("file") or "")
    if not inside or not name:
        return None

    folder = project_path / inside
    if folder.name == LIVE_LABEL or _VERSION_FOLDER.fullmatch(folder.name):
        folder = folder.parent

    candidates = [folder / name]  # a version file published flat, before the vNNN folders
    version = _VERSION_IN_FILE.search(name)
    if version:
        version_folder = folder / version.group(1)
        # The layered USD writers name the root of a version without its number.
        candidates = [version_folder / name, version_folder / strip_version(name), *candidates]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _attach_publish_comments(project_path: Path, publishes_by_step: dict[str, list[dict[str, Any]]]) -> None:
    """Attach each publish's modif-log comment as event['description'] (in place).

    The comment (the publish description) lives in modif_logs.json inside the
    variant folder. An event's dest_folder may point at that folder or at one of
    its vNNN/ or live/ children, so we search the folder and up to two parents,
    matching by base name and preferring the entry whose timestamp equals the
    event's. Reads go through the mtime cache so disk is touched only on change.
    Best-effort — any failure just leaves description unset.
    """
    for bucket in publishes_by_step.values():
        for ev in bucket:
            rel = _folder_in_project(ev)
            fname = ev.get("file") or ""
            if not rel or not fname:
                continue
            base = get_base_name(fname)
            if not base:
                continue
            folder = project_path / rel
            for cand in (folder, folder.parent, folder.parent.parent):
                logs = _logs_named(cand, base)
                if not logs:
                    continue
                # The version in the file name is the reliable key: the log and the
                # event are timestamped separately and can straddle a minute.
                ver = _VERSION_IN_FILE.search(fname)
                exact = _log_of_publish(logs, ev, ver.group(1) if ver else None)
                # No match: leave it unset rather than borrow another version's note.
                note = exact if ver else exact or logs[0]
                if note and note.get("outside") and Path(fname).suffix in (".usd", ".usda", ".usdc"):
                    ev["outside"] = note["outside"]
                desc = (
                    (exact or {}).get("modification", "") if ver else (exact or logs[0]).get("modification", "")
                ) or ""
                if desc:
                    ev["description"] = desc
                break


@router.get("/{project}", response_model=None)
async def get_production(project: str, request: Request) -> dict[str, Any] | Response:
    """Load production.json + reconcile against publish events.

    Auto-created entities (from reconcile) are persisted before returning so
    later edits (renaming a task's label, etc.) survive.

    Served through scan_cache (single-flight + 1 s TTL, dropped on any local
    write) and answered 304 when the client's ETag still matches.
    """
    _ensure_project(project)
    try:
        result, etag = await prod.cached_production_read(project, lambda: _compute_production(project))
    except RuntimeError as e:
        # FLUX_ROOT not yet configured — return an empty shell rather than a 500.
        log.warning("Production read fallback: %s", e)
        return {
            "production": prod.default_schema(),
            "publishes_by_step": {},
            "publishes_unmatched": [],
            "sequences_on_disk": [],
            "shots_on_disk": [],
        }
    # A rename changes the shown names without touching production.json.
    etag = cast("str", alias_etag(etag))
    if not_modified(request, etag):
        return Response(status_code=304, headers={"ETag": etag})
    # Renamed artists: resolve on a copy (result is shared by scan_cache, never mutate it).
    shown = {**result, "production": prod.resolve_production_doc(result.get("production"))}
    return JSONResponse(shown, headers={"ETag": etag})


async def _compute_production(project: str) -> dict[str, Any]:
    """The full production read (disk scan + reconcile), run in a worker thread."""
    loop = asyncio.get_running_loop()

    def _do() -> dict[str, Any]:
        production = prod.load_production(project)
        try:
            events = get_all_events(limit=10_000, action="publish", project=project)
        except RuntimeError:
            events = []
        project_tokens = load_tokens(get_project_path(project))
        # Disk-scan: surface assets / shots scaffolded outside the Production tab so
        # non-empty step folders and their task folders appear before any publish.
        try:
            disk_assets = prod.scan_project_assets(get_project_path(project), project_tokens)
        except Exception as e:  # noqa: BLE001 - the planning loads without the disk scan
            log.warning("disk_scan (assets) failed: %s", e)
            disk_assets = []
        try:
            disk_shots = prod.scan_project_shots(get_project_path(project), project_tokens)
        except Exception as e:  # noqa: BLE001 - the planning loads without the disk scan
            log.warning("disk_scan (shots) failed: %s", e)
            disk_shots = []

        # The scans above take seconds: a status set meanwhile (Discord button) must
        # not be overwritten, so a conflicting write restarts from the stored doc.
        publishes_by_step: dict[str, list[dict[str, Any]]] = {}
        unmatched: list[Any] = []
        version: str | None = None
        for attempt in range(3):
            version = prod.version_of(production)
            # Snapshot the state we would persist, to skip a disk write when nothing changed.
            before = _fingerprint(production)
            production, publishes_by_step, unmatched = prod.reconcile(
                production,
                events,
                disk_assets,
                disk_shots,
            )
            # Disk → logical: drop AUTO entities whose folder was deleted on disk.
            # User-planned entities are never auto-pruned (guards against OneDrive/AV
            # hiccups); they are removed explicitly from the Publisher instead.
            try:
                prod.prune_absent_auto(get_project_path(project), production)
            except Exception as e:  # noqa: BLE001 - a prune failure keeps the entities
                log.warning("prune_absent_auto failed: %s", e)
            if _fingerprint(production) == before:
                break
            try:
                version = prod.save_production_if(project, production, version) or version
                break
            except prod.StaleProductionError:
                # Last attempt: *version* stays old, so a save of this copy gets a 409.
                if attempt < 2:
                    production = prod.load_production(project)
        try:
            _attach_publish_comments(get_project_path(project), publishes_by_step)
            _attach_publish_paths(get_project_path(project), publishes_by_step)
        except Exception as e:  # noqa: BLE001 - comments and paths are a bonus on the events
            log.warning("publish comments or paths not attached: %s", e)
        seqs_on_disk = sorted({d["seq"] for d in disk_shots if d.get("seq")})
        shot_keys: set[tuple[str, str]] = set()
        for disk_shot in disk_shots:
            if disk_shot.get("seq") and disk_shot.get("shot"):
                shot_keys.add((disk_shot["seq"], disk_shot["shot"]))
        return {
            "production": production,
            "production_version": version,
            "publishes_by_step": publishes_by_step,
            "publishes_unmatched": unmatched,
            "sequences_on_disk": seqs_on_disk,
            "shots_on_disk": [list(key) for key in sorted(shot_keys)],
        }

    return await loop.run_in_executor(HEAVY, _do)


def _assemble_changed_shots(
    project: str, before: dict[str, Any], after: dict[str, Any], changed: list[tuple[str, str]]
) -> list[dict[str, Any]]:
    """Assemble again the USD of the shots whose casting or range this save changed, and say what did not follow.

    *changed* receives the (seq, shot) of those that were written.
    """
    from features.usd import api as usd_api  # noqa: PLC0415 - loads pxr

    project_path = get_project_path(project)
    assembled: list[dict[str, Any]] = []
    for seq, shot in usd_api.find_changed_shots(project_path, before, after):
        report, problem = usd_api.refresh_shot(project_path, seq, shot)
        if report is not None and report.files:
            changed.append((seq, shot))
        assembled.append({"seq": seq, "shot": shot, "warnings": usd_api.not_followed(report, problem)})
    return assembled


@router.put("/{project}")
async def put_production(project: str, payload: ProductionPayload) -> dict[str, Any]:
    """Replace production.json with *payload.production* (atomic), then mirror the
    planning to disk.

    The disk mirror is the Production → Disk half of the bidirectional sync: every
    asset / sequence / shot / step / task declared in production.json is ensured
    to exist on disk. It is strictly CREATE-ONLY (see flux_production services/disk_sync.py):
    a save can add missing folders but can never delete, move or overwrite existing
    files. A sync failure never fails the save — the planning is persisted first.

    409 when *base_version* is given and the store moved since (status set from
    Discord, other window): nothing is written, the detail carries the stored doc.
    """
    _ensure_project(project)
    loop = asyncio.get_running_loop()
    previous = await loop.run_in_executor(None, lambda: prod.load_production(project))
    # A stale client (other window / machine) must not bring back a deleted seq / shot.
    prod.keep_archived_out(payload.production, previous)
    # Locked seq / shot records come back as stored.
    locked_kept = prod.keep_locked(payload.production, previous)
    # A junior changes task progress, not the seq / shot records.
    from features.roles import api as roles_api  # noqa: PLC0415 - loaded on use

    if not roles_api.can(project, "edit_entity"):
        locked_kept += prod.keep_all_records(payload.production, previous)
    try:
        version = await loop.run_in_executor(
            None, lambda: prod.save_production_if(project, payload.production, payload.base_version)
        )
    except prod.StaleProductionError as exc:
        prod.invalidate_scan_cache()  # the bot writes without a request: do not serve the old read
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Production modifiée ailleurs : enregistrement refusé.",
                "production_version": exc.version,
                "production": prod.resolve_production_doc(exc.current),
            },
        ) from exc
    if version is None:
        raise HTTPException(status_code=500, detail="Écriture production.json échouée")
    # Phone notify: a new assignee or retake, seen as a diff of the saved doc.
    try:
        from features.notify import api as notify_api  # noqa: PLC0415 - loaded on use

        notify_api.on_production(project, previous, payload.production, config.get_current_user() or "")
    except Exception as e:  # noqa: BLE001 — the save already succeeded
        log.warning("Notify after Production save skipped for %r: %s", project, e)

    synced = {}
    try:
        synced = await loop.run_in_executor(
            None, lambda: prod.sync_production_to_disk(get_project_path(project), payload.production)
        )
    except Exception as e:  # noqa: BLE001 — sync is best-effort, save already succeeded
        log.warning("Production→disk sync failed for %r: %s", project, e)

    # A casting or frame range edit assembles that shot again, once the sync has made a new shot known.
    assembled: list[dict[str, Any]] = []
    changed_shots: list[tuple[str, str]] = []
    try:
        assembled = await loop.run_in_executor(
            None, lambda: _assemble_changed_shots(project, previous, payload.production, changed_shots)
        )
    except Exception as e:  # noqa: BLE001 — the save already succeeded
        log.warning("Shots not assembled after the Production save of %r: %s", project, e)
    # P0 Houdini Work: an open Houdini follows the new shots (range + layer reload).
    try:
        from dcc.houdini.shot_sync import notify_shot_stages_async  # noqa: PLC0415 - loaded on use

        notify_shot_stages_async(project, changed_shots)
    except Exception as e:  # noqa: BLE001 — best effort
        log.warning("Houdini shot stage sync failed for %r: %s", project, e)

    return {
        "success": True,
        "production_version": version,
        "synced": synced,
        "shots_assembled": assembled,
        "locked_kept": locked_kept,
    }


@router.post("/{project}/comment")
async def notify_comment(project: str, payload: CommentNotify) -> dict[str, Any]:
    """Emit an activity event when a comment is posted.

    Persistence of the comment itself lives in production.json (frontend writes
    it there via the normal debounced PUT). This endpoint only fans out the
    notification so favorited-task subscribers can see it in Activity.
    """
    _ensure_project(project)
    user = config.get_current_user() or "unknown"
    # A versionless filename so the client's Fav filter parses it with the same rules
    # as a publish event (flux_naming.parse_filename).
    task = payload.task or default_task(load_tokens(get_project_path(project)), payload.step)
    filename = strip_version(build_asset_filename(project, payload.type, payload.name, payload.step, task))
    action = RETAKE_ACTION if payload.retake else "comment"
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(
        None,
        lambda: log_event(user, action, project, filename=filename, text=_excerpt(payload.text)),
    )
    return {"success": True}


class ShotRetake(BaseModel):
    seq: str
    shot: str
    step: str
    text: str


@router.post("/{project}/retake")
async def add_shot_retake(project: str, payload: ShotRetake) -> dict[str, Any]:
    """Add one 'retake' comment to a shot step (an idea of the board shotboard
    sent to Production). Read, append, save in one step on the backend: the board never
    PUTs the whole production.json. A locked shot still takes it (step progress stays
    editable on a locked record, flux_production core/locks.py)."""
    _ensure_project(project)
    user = config.get_current_user() or "unknown"
    loop = asyncio.get_running_loop()

    def _do() -> dict[str, Any]:
        production = prod.load_production(project)
        previous = copy.deepcopy(production)
        now = datetime.now()
        comment = prod.add_shot_retake_comment(
            production,
            payload.seq,
            payload.shot,
            payload.step,
            payload.text,
            user,
            now.strftime("%Y-%m-%d"),
            now.strftime("%H:%M"),
        )
        if not prod.save_production(project, production):
            raise RuntimeError("Écriture production.json échouée")
        return {"previous": previous, "production": production, "comment": comment}

    try:
        res = await loop.run_in_executor(None, _do)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        log.exception("shot retake failed")
        raise HTTPException(status_code=500, detail=str(e)) from e
    # Same side effects as a retake typed in the task panel: phone notify, Activity event.
    try:
        from features.notify import api as notify_api  # noqa: PLC0415 - loaded on use

        notify_api.on_production(project, res["previous"], res["production"], user)
    except Exception as e:  # noqa: BLE001 — the retake is saved
        log.warning("Notify after board retake skipped for %r: %s", project, e)
    try:
        tokens = load_tokens(get_project_path(project))
        filename = strip_version(
            build_shot_filename(
                project,
                payload.seq,
                payload.shot,
                payload.step,
                default_task(tokens, payload.step, is_shot=True),
                ep=ep_of_seq(tokens, payload.seq),
            )
        )
        await loop.run_in_executor(
            None, lambda: log_event(user, RETAKE_ACTION, project, filename=filename, text=_excerpt(payload.text))
        )
    except Exception as e:  # noqa: BLE001
        log.warning("Activity event after board retake skipped for %r: %s", project, e)
    return {"ok": True, "comment": res["comment"]}


# ── Delete = archive (never hard-delete) ──────────────────────────────────────


class ArchiveRequest(BaseModel):
    rel_path: str


@router.get("/{project}/entity-folder")
async def entity_folder(
    project: str,
    kind: str = "asset",
    type: str = "",
    name: str = "",
    seq: str = "",
    shot: str = "",
    count: bool = True,
) -> dict[str, Any]:
    """Resolve a Production entity's on-disk folder and report existence + file
    count, so the UI can warn before archiving (prevention message).
    count=false skips the file count (open in the Folder Manager)."""
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()

    def _do() -> dict[str, Any]:
        rel = prod.resolve_entity_rel(project_path, kind, type, name, seq, shot)
        if rel is None:
            return {"rel_path": "", "exists": False, "file_count": 0}
        return prod.inspect_folder(project_path, rel, count=count)

    return await loop.run_in_executor(None, _do)


@router.post("/{project}/open-json")
def open_production_json(project: str) -> dict[str, Any]:
    """Open the project's production.json in the system editor. The path is
    resolved here, never sent by the client."""
    _ensure_project(project)
    # Only the file backend keeps production metadata in that file: with SQLite or
    # remote, a leftover production.json would be stale, so refuse instead.
    if not isinstance(get_repository(), JsonFileRepository):
        raise HTTPException(
            status_code=409,
            detail="Pas de fichier JSON à ouvrir : les données de production sont dans la base (SQLite ou serveur).",
        )
    path = get_project_production_path(project)
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"production.json introuvable pour {project}")
    opener = getattr(os, "startfile", None)  # Windows only
    if opener is None:
        raise HTTPException(status_code=409, detail="Ouverture du fichier disponible sous Windows uniquement.")
    try:
        opener(str(path))
    except OSError as exc:
        log.warning("Cannot open %s: %s", path, exc)
        raise HTTPException(
            status_code=409,
            detail="Windows n'a pas pu ouvrir le fichier : associez un éditeur aux fichiers .json.",
        ) from exc
    return {"ok": True}


@router.post("/{project}/archive")
async def archive_entity(project: str, payload: ArchiveRequest) -> dict[str, Any]:
    """Move an entity folder into <project>/ARCHIVE/<timestamp>/. The frontend
    removes the logical entity from production.json AFTER this succeeds."""
    _ensure_project(project)
    _require_role(project, "edit_entity")
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()
    try:
        archived = await loop.run_in_executor(None, lambda: prod.archive_folder(project_path, payload.rel_path))
    except FileNotFoundError:
        # Nothing on disk to archive — treat as success so the caller can still
        # drop the (ghost) logical entity.
        return {"archived": False, "reason": "not_found"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        log.exception("archive failed")
        raise HTTPException(status_code=500, detail=str(e)) from e
    try:
        dropped = await loop.run_in_executor(None, lambda: prod.drop_tokens_under(project_path, payload.rel_path))
    except Exception as e:  # noqa: BLE001 - the folder is archived, tokens are secondary
        log.warning("drop_tokens_under %s failed: %s", payload.rel_path, e)
        dropped = []
    return {"archived": True, "archived_to": archived, "tokens_dropped": dropped}


class DeleteSeqShotRequest(BaseModel):
    kind: str  # 'seq' | 'shot'
    seq: str
    shot: str = ""


@router.post("/{project}/delete-seq-shot")
async def delete_seq_shot(project: str, payload: DeleteSeqShotRequest) -> dict[str, Any]:
    """Delete a sequence / shot: archive its folder (shots/[ep/]seq[/shot]), drop
    its tokens and remove it from production.json in one go, with a tombstone so neither
    an old publish nor a stale save brings it back."""
    _ensure_project(project)
    _require_role(project, "edit_entity")
    if payload.kind not in ("seq", "shot"):
        raise HTTPException(status_code=400, detail=f"kind invalide : {payload.kind!r}")
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()

    def _do() -> dict[str, Any]:
        production = prod.load_production(project)
        prod.ensure_unlocked(production, payload.kind, payload.seq, payload.shot)
        res = prod.delete_seq_shot(project_path, production, payload.kind, payload.seq, payload.shot)
        if not prod.save_production(project, production):
            raise RuntimeError("Écriture production.json échouée")
        return res

    try:
        res = await loop.run_in_executor(None, _do)
    except prod.LockedError as e:
        raise HTTPException(status_code=423, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        log.exception("delete-seq-shot failed")
        raise HTTPException(status_code=500, detail=str(e)) from e
    return {"ok": True, **res}


class RenameSeqShotRequest(BaseModel):
    kind: str  # 'seq' | 'shot'
    seq: str
    shot: str = ""
    new: str  # token value, a bare number (010 / 0020)


@router.post("/{project}/rename-seq-shot")
async def rename_seq_shot(project: str, payload: RenameSeqShotRequest) -> dict[str, Any]:
    """Rename a sequence / shot in production.json AND on disk. Refused (409) while it
    holds artist files: publishes carry the name in their files and USD paths."""
    _ensure_project(project)
    _require_role(project, "edit_entity")
    if payload.kind not in ("seq", "shot"):
        raise HTTPException(status_code=400, detail=f"kind invalide : {payload.kind!r}")
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()

    def _do() -> dict[str, Any]:
        prod.ensure_unlocked(prod.load_production(project), payload.kind, payload.seq, payload.shot)
        found = prod.rename_blockers(project_path, payload.kind, payload.seq, payload.shot)
        if found:
            shown = ", ".join(found[:4]) + (f" (+{len(found) - 4})" if len(found) > 4 else "")
            raise PermissionError(
                f"{len(found)} fichier(s) publie(s) : renommer casserait leurs noms et "
                f"leurs chemins USD. Cree plutot un nouveau shot. {shown}"
            )
        production = prod.load_production(project)
        prod.rename_in_production(production, payload.kind, payload.seq, payload.shot, payload.new)
        # Saved first: the new shot stage reads its casting / range from production.json.
        if not prod.save_production(project, production):
            raise RuntimeError("Écriture production.json échouée")
        return prod.rename_on_disk(project_path, payload.kind, payload.seq, payload.shot, payload.new)

    try:
        res = await loop.run_in_executor(None, _do)
    except prod.LockedError as e:
        raise HTTPException(status_code=423, detail=str(e)) from e
    except PermissionError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        log.exception("rename-seq-shot failed")
        raise HTTPException(status_code=500, detail=str(e)) from e
    return {"ok": True, **res}


class RenameAssetRequest(BaseModel):
    type: str
    name: str
    new: str


@router.post("/{project}/rename-asset")
async def rename_asset(project: str, payload: RenameAssetRequest) -> dict[str, Any]:
    """Rename an asset in production.json AND on disk. Refused (409) while its folder holds
    files: they carry the old name, so the asset would be split in two."""
    _ensure_project(project)
    _require_role(project, "edit_entity")
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()

    def _do() -> dict[str, Any]:
        found = prod.asset_rename_blockers(project_path, payload.type, payload.name)
        if found:
            raise PermissionError(
                f"{payload.name} contient déjà {len(found)} fichier(s) : le renommer casserait leurs noms et "
                f"les scènes qui les utilisent. Crée plutôt un nouvel asset. Ex. : {found[0]}"
            )
        production = prod.load_production(project)
        prod.rename_asset_in_production(production, payload.type, payload.name, payload.new)
        if not prod.save_production(project, production):
            raise RuntimeError("Écriture production.json échouée")
        # The old folder is empty: gone first, or the next disk scan brings the old name back.
        archived = prod.archive_renamed_asset(project_path, payload.type, payload.name)
        prod.sync_production_to_disk(project_path, production)
        return {"archived": archived}

    try:
        res = await loop.run_in_executor(None, _do)
    except PermissionError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        log.exception("rename-asset failed")
        raise HTTPException(status_code=500, detail=str(e)) from e
    return {"ok": True, **res}


class LockSeqShotRequest(BaseModel):
    kind: str  # 'seq' | 'shot'
    seq: str
    shot: str = ""
    locked: bool
    phrase: str = ""  # "Understand" to unlock


@router.post("/{project}/lock")
async def lock_seq_shot(project: str, payload: LockSeqShotRequest) -> dict[str, Any]:
    """Lock / unlock a sequence or shot. Anyone can; unlocking needs the
    phrase. A lock blocks editing, renaming and deleting the record."""
    _ensure_project(project)
    if payload.kind not in ("seq", "shot"):
        raise HTTPException(status_code=400, detail=f"kind invalide : {payload.kind!r}")
    user = config.get_current_user() or "unknown"
    loop = asyncio.get_running_loop()

    def _do() -> dict[str, Any]:
        production = prod.load_production(project)
        entity = prod.set_lock(
            production, payload.kind, payload.seq, payload.shot, payload.locked, user, payload.phrase
        )
        if not prod.save_production(project, production):
            raise RuntimeError("Écriture production.json échouée")
        return {"locked": entity.get(prod.LOCK_KEY)}

    try:
        res = await loop.run_in_executor(None, _do)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        log.exception("lock-seq-shot failed")
        raise HTTPException(status_code=500, detail=str(e)) from e
    return {"ok": True, **res}


# ── Composer token archive (Publisher ghost-token cross) ──────────────────────


class ArchiveTokenRequest(BaseModel):
    field: str = "name"  # 'name' | 'task' | 'seq' | 'shot'
    type: str = ""
    name: str = ""
    step: str = ""
    task: str = ""
    seq: str = ""
    shot: str = ""


def _resolve_token_rel(project_path: Path, req_like: object) -> tuple[str | None, tuple[str, ...] | None]:
    """(project-relative folder, token to drop) for a composer token, or (None, None)
    when the field is unsupported. The token is ``(section, value)``, or
    ``("task", step, task)`` for a task value of a step."""
    field = (getattr(req_like, "field", "") or "").lower()
    typ = getattr(req_like, "type", "") or ""
    name = getattr(req_like, "name", "") or ""
    step = getattr(req_like, "step", "") or ""
    task = getattr(req_like, "task", "") or ""
    seq = getattr(req_like, "seq", "") or ""
    shot = getattr(req_like, "shot", "") or ""

    if field == "name":
        rel = prod.resolve_entity_rel(project_path, "asset", typ, name)
        return rel, ("name", name)
    if field == "task":
        rel = prod.ref_media().resolve_ref_root(project_path, "asset", type_=typ, name=name, step=step, task=task)
        return rel or None, ("task", step, task)
    if field == "seq":
        return prod.resolve_entity_rel(project_path, "seq", seq=seq), ("seq", seq)
    if field == "shot":
        rel = prod.resolve_entity_rel(project_path, "shot", seq=seq, shot=shot)
        return rel, ("shot", f"{seq}/{shot}")
    return None, None


def _drop_token(project_path: Path, tok: tuple[str, ...]) -> None:
    """Remove a token returned by _resolve_token_rel from tokens.json."""
    if tok[0] != "task":
        remove_token(project_path, tok[0], tok[1])
        return
    _section, step, task = tok
    tokens = load_tokens(project_path)
    by_step = cast("dict[str, Any]", tokens.get("task") or {})
    entry = cast("dict[str, Any]", by_step.get(step) or {})
    values = cast("list[str]", entry.get("values") or [])
    if task in values and task != entry.get("default"):
        values.remove(task)
        save_tokens(project_path, tokens)


@router.get("/{project}/token-folder")
async def token_folder(
    project: str,
    field: str = "name",
    type: str = "",
    name: str = "",
    step: str = "",
    task: str = "",
    seq: str = "",
    shot: str = "",
) -> dict[str, Any]:
    """Resolve a composer token's on-disk folder + file count, to warn before
    archiving the token from the Publisher."""
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()

    ref = SimpleNamespace(field=field, type=type, name=name, step=step, task=task, seq=seq, shot=shot)

    def _do() -> dict[str, Any]:
        rel, _tok = _resolve_token_rel(project_path, ref)
        if not rel:
            return {"rel_path": "", "exists": False, "file_count": 0}
        return prod.inspect_folder(project_path, rel)

    return await loop.run_in_executor(None, _do)


@router.post("/{project}/archive-token")
async def archive_token(project: str, payload: ArchiveTokenRequest) -> dict[str, Any]:
    """Archive a composer token's folder (into ARCHIVE/) and drop the token from
    tokens.json. Never hard-deletes — mirrors the entity archive flow."""
    _ensure_project(project)
    _require_role(project, "edit_entity")
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()

    def _do() -> dict[str, Any]:
        rel, tok = _resolve_token_rel(project_path, payload)
        if not rel:
            raise HTTPException(status_code=400, detail=f"Token non résolu : {payload.field!r}")
        archived_to = None
        try:
            archived_to = prod.archive_folder(project_path, rel)
        except FileNotFoundError:
            pass  # ghost with no folder — still drop the token below
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if tok is not None:
            try:
                _drop_token(project_path, tok)
            except Exception as e:  # noqa: BLE001 — token removal is best-effort
                log.warning("remove token %s failed: %s", tok, e)
        return {"archived": archived_to is not None, "archived_to": archived_to}

    try:
        return await loop.run_in_executor(None, _do)
    except HTTPException:
        raise
    except Exception as e:
        log.exception("archive_token failed")
        raise HTTPException(status_code=500, detail=str(e)) from e


# NOTE: the old POST /{project}/materialize endpoint (manual "Create on Disk")
# was removed. Disk structure is now created automatically and bidirectionally:
#   * Production → Disk : PUT /{project} mirrors the planning to disk (create-only,
#     see flux_production services/disk_sync.py).
#   * Disk → Production : GET /{project} adopts on-disk assets/shots via disk_scan.


# ── Reference media (/ref embed zone) ─────────────────────────────────────────


class ImageOwnerIn(BaseModel):
    id: str
    kind: Literal["asset", "shot"]
    name: str
    type: str = ""
    seq: str = ""


class ImagesExport(BaseModel):
    owners: list[ImageOwnerIn]
    dest_dir: str  # absolute folder chosen via the OS dialog


class RefExport(BaseModel):
    rel_path: str = ""
    name: str  # live.<ext> or vNNN.<ext>
    dest_path: str  # absolute path chosen via the OS save dialog


@router.get("/{project}/ref/resolve")
async def resolve_ref(
    project: str,
    kind: str = "asset",
    type: str = "",
    name: str = "",
    seq: str = "",
    shot: str = "",
    step: str = "",
    task: str = "",
) -> dict[str, Any]:
    """Resolve the project-relative root of a step / task (where /ref lives)."""
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()
    rel = await loop.run_in_executor(
        None,
        lambda: prod.ref_media().resolve_ref_root(
            project_path,
            kind,
            type,
            name,
            seq,
            shot,
            step,
            task,
        ),
    )
    return {"rel_path": rel}


@router.post("/{project}/ref")
async def deposit_ref(project: str, request: Request, rel_path: str = "", filename: str = "") -> dict[str, Any]:
    """Store a dropped image/video as the next version and refresh live.

    The body is the raw file bytes (the renderer POSTs the File directly);
    `rel_path` is the project-relative root of the step / task.
    """
    _ensure_project(project)
    data = await request.body()
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None,
            lambda: prod.ref_media().deposit(
                project_path,
                rel_path,
                filename,
                data,
                config.get_current_user() or "",
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        log.exception("ref deposit failed")
        raise HTTPException(status_code=500, detail=str(e)) from e
    return result


@router.get("/{project}/ref/latest")
async def latest_ref(project: str, rel_path: str = "") -> dict[str, Any]:
    """Return info about the current live file, or {found: false} when empty."""
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()
    try:
        info = await loop.run_in_executor(None, lambda: prod.ref_media().latest(project_path, rel_path))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not info:
        return {"found": False}
    return {"found": True, **info}


@router.get("/{project}/ref/versions")
async def ref_versions(project: str, rel_path: str = "") -> dict[str, Any]:
    """Every version of a /ref zone, newest first, from its modif log (retake 10)."""
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()
    try:
        rows = await loop.run_in_executor(None, lambda: prod.ref_media().versions(project_path, rel_path))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"versions": rows}


class ShotPreviewQuery(BaseModel):
    seq: str
    shot: str
    steps: list[str] = []


class ShotPreviewsRequest(BaseModel):
    shots: list[ShotPreviewQuery]


@router.post("/{project}/shot-previews")
async def shot_previews(project: str, payload: ShotPreviewsRequest) -> dict[str, Any]:
    """live media of each step of the given shots (Timeline preview, auto edit)."""
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()

    def _do() -> list[dict[str, Any]]:
        previews: list[dict[str, Any]] = []
        for query in payload.shots:
            media = prod.ref_media().shot_previews(project_path, query.seq, query.shot, query.steps)
            previews.append({"seq": query.seq, "shot": query.shot, "media": media})
        return previews

    return {"shots": await loop.run_in_executor(None, _do)}


class MontageClipIn(BaseModel):
    seq: str = ""
    shot: str = ""
    frames: int = 1
    media: dict[str, Any] | None = None  # {step, label, rel_path, file, source} as shot-previews gave it


class MontageExportRequest(BaseModel):
    name: str = "montage"
    dest_dir: str
    fps: float = 24
    mov: bool = True
    folder: bool = True
    clips: list[MontageClipIn]


@router.post("/{project}/montage/export")
async def export_montage(project: str, payload: MontageExportRequest) -> dict[str, Any]:
    """Export the Timeline auto edit: media + .otio + .edl and/or one H.264 .mov."""
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None,
            lambda: prod.export_montage(
                project_path,
                [c.model_dump() for c in payload.clips],
                payload.fps,
                payload.dest_dir,
                payload.name,
                payload.mov,
                payload.folder,
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/{project}/ref/file")
async def stream_ref(project: str, rel_path: str = "", name: str = "", scope: str = "ref") -> FileResponse:
    """Stream a ref file (Range-enabled by FileResponse) for the <img>/<video> src.

    scope="publish": a published image/video of the variant folder `rel_path`,
    *name* ``live/<f>`` or ``vNNN/<f>`` (Timeline preview fallback), not its /ref zone.
    """
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()
    resolver = prod.ref_media().resolve_publish_file if scope == "publish" else prod.ref_media().resolve_file
    try:
        path = await loop.run_in_executor(None, lambda: resolver(project_path, rel_path, name))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Fichier introuvable") from exc
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type)


class RefFileOp(BaseModel):
    rel_path: str = ""
    name: str  # vNNN.<ext>


@router.post("/{project}/ref/delete")
async def delete_ref_version(project: str, payload: RefFileOp) -> dict[str, Any]:
    """Delete one version of a /ref zone; live is re-pointed to the newest remaining one."""
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None, lambda: prod.ref_media().delete_version(project_path, payload.rel_path, payload.name)
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Fichier introuvable") from exc


@router.post("/{project}/ref/restore")
async def restore_ref_version(project: str, payload: RefFileOp) -> dict[str, Any]:
    """Set an older version as live (re-deposited as the next version)."""
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None,
            lambda: prod.ref_media().restore_version(
                project_path, payload.rel_path, payload.name, config.get_current_user() or ""
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Fichier introuvable") from exc


@router.post("/{project}/images/export")
async def export_images(project: str, payload: ImagesExport) -> dict[str, Any]:
    """Copy the thumbnail and the references of assets and shots to a new folder of *dest_dir*."""
    _ensure_project(project)
    owners = [_image_owner(owner) for owner in payload.owners]
    images = prod.image_export()
    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None, lambda: images.export(get_project_path(project), owners, Path(payload.dest_dir))
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Dossier introuvable") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"folder": str(result.folder), "count": result.count}


@router.post("/{project}/ref/export")
async def export_ref(project: str, payload: RefExport) -> dict[str, Any]:
    """Copy a ref file to a user-chosen destination (download button)."""
    _ensure_project(project)
    project_path = get_project_path(project)
    loop = asyncio.get_running_loop()
    try:
        dest = await loop.run_in_executor(
            None, lambda: prod.ref_media().export_to(project_path, payload.rel_path, payload.name, payload.dest_path)
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Fichier introuvable") from exc
    except Exception as e:
        log.exception("ref export failed")
        raise HTTPException(status_code=500, detail=str(e)) from e
    return {"ok": True, "dest": str(dest)}


# ── helpers ──────────────────────────────────────────────────────────────────


def _image_owner(owner: ImageOwnerIn) -> prod.ImageOwner:
    return prod.ImageOwner(**owner.model_dump())


def _fingerprint(production: dict[str, Any]) -> tuple[Any, ...]:
    """Cheap change-detection: ids and step rows that reconcile can add.

    We use it to skip a disk write when reconcile did not add/mutate anything.
    """

    def rows(entities: list[dict[str, Any]]) -> tuple[Any, ...]:
        found: list[tuple[Any, ...]] = []
        for entity in entities:
            for row in entity.get("steps", []):
                tasks = tuple(row.get("known_tasks", []))
                tokens = tuple(row.get("step_tokens", []))
                found.append((entity.get("id"), row.get("id"), tasks, tokens))
        return tuple(found)

    asset_ids = tuple(a.get("id") for a in production.get("assets", []))
    seq_ids = tuple(s.get("id") for s in production.get("sequences", []))
    shot_ids: list[tuple[Any, Any]] = []
    for shot in production.get("shots", []):
        shot_ids.append((shot.get("seq_id"), shot.get("id")))
    return (asset_ids, rows(production.get("assets", [])), seq_ids, tuple(shot_ids), rows(production.get("shots", [])))
