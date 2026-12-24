"""FLUX Work: versions of a work scene, whatever its software (ADR 0051, 0090, 0103: one work = one scene).

One folder per entity, software and step::

    assets/<type>/<name>/work/<software>/<step>/
    shots/[<ep>/]<seq>/[<shot>/]work/<software>/<step>/
        w000.hip + w000.json       template (version 0), copied by FLUX
        w001.hipnc + w001.json ... versions, never overwritten, no LIVE
        lock.json                  indicative lock (who, host, since)

The extension of a Houdini scene follows the license that saved it (.hip / .hiplc / .hipnc). The software writes
the scene itself (ADR 0005). This module handles the metadata of one task folder: listing, reservation of the next
number (exclusive creation of ``wNNN.json``, state ``writing``), commit (``state: ok`` once the scene is on disk), the
lock, the divergence check and the copy of the template into ``w000``. Several artists by mistake (not at the same time)
must never overwrite each other: a number is taken by an atomic create, never reused. A manifest carries its
work (``WorkRef``), so an opened scene knows its task from its own path (``identify``).
Where the task folder lives (project tokens and layout) is the pipe's business: the caller passes the folder.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import os
import re
import shutil
import socket
import time
from dataclasses import asdict, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from flux_runtime.logs import get_logger

from flux_work.core.ports import Document
from flux_work.core.work_ref import WorkRef

log = get_logger(__name__)

# The works of an entity: <entity>/work/<software>/<step> (flux_naming WORK_DIR is "work").
WORK_DIR = "work"
VERSION_RE = re.compile(r"^w(\d{3,})\.json$")
LOCK_NAME = "lock.json"
STATE_WRITING = "writing"
STATE_OK = "ok"
# A reservation still "writing" after this long is a crashed save (shown, never reused).
STALE_WRITING_S = 15 * 60

# Network a task's content lives in: SOP for cfx / fx, LOP for light / render.
TASK_CATEGORY = {"cfx": "Sop", "fx": "Sop", "light": "Lop", "render": "Lop"}
# A project overrides a shipped template with <project>/template/houdini_work/<step>.hip (or .hiplc / .hipnc).
PROJECT_TEMPLATES = ("template", "houdini_work")
# Scene extensions, by Houdini license.
HIP_EXTS = (".hip", ".hiplc", ".hipnc")
# Softwares with work scenes and the extensions of their scenes, the default one first. Unreal is not one: its scenes
# live inside an Unreal project and cannot be copied out of it.
SOFTWARE_EXTS = {
    "houdini": HIP_EXTS,
    "maya": (".ma", ".mb"),
    "blender": (".blend",),
    "zbrush": (".zpr", ".ztl"),
    "substance_painter": (".spp",),
    "substance_designer": (".sbs",),
    "mari": (".mra",),
    "marvelous": (".zprj",),
    "nuke": (".nk", ".nknc"),
    "photoshop": (".psd", ".psb"),
}
SCENE_EXTS = tuple(itertools.chain.from_iterable(SOFTWARE_EXTS.values()))


class WorkError(ValueError):
    """Bad request on the work store (unknown task, bad name, wrong state)."""


def software_of(scene: str | Path) -> str:
    """The software that writes files like *scene*, empty when it is no work scene."""
    ext = Path(scene).suffix.lower()
    for software, exts in SOFTWARE_EXTS.items():
        if ext in exts:
            return software
    return ""


def hip_ext_for_license(category: str) -> str:
    """Scene extension Houdini writes under *category* (``hou.licenseCategory()`` name).

    Commercial .hip, Indie .hiplc, anything else (Apprentice, Education...) .hipnc.
    """
    name = str(category or "").split(".")[-1].strip().lower()
    if name == "commercial":
        return ".hip"
    if name == "indie":
        return ".hiplc"
    return ".hipnc"


def template_hip(project_path: str | Path, task: str, bundled: Path) -> tuple[Path | None, str]:
    """(template scene of *task*, "project" | "flux"), (None, "") when there is none.

    *bundled* holds the templates shipped with FLUX (<step>.hip, default_sop.hip, default_lop.hip). FLUX falls back
    on the default scene of the task's network (SOP or LOP).
    """
    task = (task or "").strip()
    own = _first_file(Path(project_path).joinpath(*PROJECT_TEMPLATES), task, HIP_EXTS) if task else None
    if own is not None:
        return own, "project"

    for stem in (task, "default_" + TASK_CATEGORY.get(task, "Sop").lower()):
        shipped = _first_file(bundled, stem, HIP_EXTS) if stem else None
        if shipped is not None:
            return shipped, "flux"
    return None, ""


def version_name(number: int) -> str:
    """``w007`` for 7."""
    return f"w{number:03d}"


# ── versions ──────────────────────────────────────────────────────────────────


def list_versions(folder: str | Path) -> list[Document]:
    """Manifests of *folder*, oldest first.

    A reservation left ``writing`` is flagged ``stale`` after STALE_WRITING_S (crashed save).
    """
    folder = Path(folder)
    if not folder.is_dir():
        return []

    out: list[Document] = []
    now = time.time()
    for path in folder.iterdir():
        match = VERSION_RE.match(path.name)
        if not match:
            continue
        data = _read_json(path) or {"state": "unreadable"}
        version = version_name(int(match.group(1)))
        data["version"] = version
        scene = _scene_of(folder, version)
        data["scene"] = _posix(scene) if scene else ""
        if data.get("state") == STATE_WRITING:
            try:
                data["stale"] = now - path.stat().st_mtime > STALE_WRITING_S
            except OSError:
                data["stale"] = True
        out.append(data)

    out.sort(key=lambda manifest: _number(str(manifest["version"])))
    return out


def latest_ok(folder: str | Path) -> Document | None:
    """Newest committed version (the template w000 counts)."""
    ok = [version for version in list_versions(folder) if version.get("state") == STATE_OK]
    return ok[-1] if ok else None


def reserve_version(
    folder: str | Path,
    ref: WorkRef,
    *,
    author: str,
    host: str = "",
    based_on: str = "",
    comment: str = "",
    software_version: str = "",
    license: str = "",
    category: str = "",
    ext: str = "",
    template: bool = False,
) -> Document:
    """Take the next number by creating ``wNNN.json`` exclusively (state ``writing``).

    Two hosts asking at the same time get two different numbers. *template* reserves ``w000`` (refused when it
    already exists). *ext* = scene extension (default: the one of *license* for Houdini, else the first of
    the software). Returns the manifest + the path to write (``scene``).
    """
    folder = Path(folder)
    allowed = SOFTWARE_EXTS.get(ref.software)
    if allowed is None:
        raise WorkError(f"Logiciel de travail inconnu : {ref.software!r}")
    default_ext = hip_ext_for_license(license) if ref.software == "houdini" else allowed[0]
    ext = (ext or default_ext).lower()
    if ext not in allowed:
        raise WorkError(f"Extension de scene invalide : {ext!r}")
    folder.mkdir(parents=True, exist_ok=True)

    taken: list[int] = []
    for version in list_versions(folder):
        taken.append(_number(str(version["version"])))
    number = 0 if template else max([n for n in taken if n > 0] + [0]) + 1
    manifest: Document = {
        "state": STATE_WRITING,
        "based_on": based_on or "",
        "author": author or "",
        "host": host or socket.gethostname(),
        "date": _now(),
        "comment": comment or "",
        "software_version": software_version or "",
        "license": license or "",
        "category": category or "",
        **asdict(ref),
    }

    # The exclusive create is the reservation: a number another host took first is skipped, never shared.
    while True:
        path = folder / (version_name(number) + ".json")
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if template:
                raise WorkError("Le template w000 existe deja") from None
            number += 1
            continue
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, ensure_ascii=False)
        break

    version = version_name(number)
    log.info("Work version reserved: %s/%s by %s", folder, version, author)
    return {**manifest, "version": version, "scene": _posix(folder / (version + ext)), "manifest": _posix(path)}


def commit_version(
    folder: str | Path,
    version: str,
    *,
    size: int = 0,
    node_types: list[object] | None = None,
    external_deps: list[object] | None = None,
    embedded_hdas: list[object] | None = None,
) -> Document:
    """Mark a reservation ``ok`` once the software has written the scene.

    No content hash: two identical saves of a .hip differ, the scene's own dirty flag replaces it.
    """
    folder = Path(folder)
    _number(version)
    path = folder / (version + ".json")
    manifest = _read_json(path)
    if manifest is None:
        raise WorkError(f"Version inconnue : {version}")
    if manifest.get("state") != STATE_WRITING:
        raise WorkError(f"{version} n'est pas en cours d'ecriture (etat {manifest.get('state')})")
    scene = _scene_of(folder, version)
    if scene is None:
        raise WorkError(f"Scene {version} absente : la sauvegarde n'a pas abouti")

    manifest.update(
        {
            "state": STATE_OK,
            "size": size or scene.stat().st_size,
            "file": scene.name,
            "node_types": node_types or [],
            "external_deps": external_deps or [],
            "embedded_hdas": embedded_hdas or [],
            "committed": _now(),
        }
    )
    _write_json(path, manifest)
    return {**manifest, "version": version, "scene": _posix(scene)}


def abort_version(folder: str | Path, version: str) -> bool:
    """Drop a reservation whose save failed (manifest + leftovers). An ``ok`` version is never removed."""
    folder = Path(folder)
    _number(version)
    path = folder / (version + ".json")
    manifest = _read_json(path)
    if manifest is None or manifest.get("state") == STATE_OK:
        return False

    for leftover in [folder / (version + ext) for ext in SCENE_EXTS] + [path]:
        with contextlib.suppress(FileNotFoundError):
            leftover.unlink()
    return True


def start_work(
    folder: str | Path,
    project_path: str | Path,
    bundled: Path,
    ref: WorkRef,
    *,
    author: str = "",
    host: str = "",
) -> Document:
    """What Houdini opens for a task: its newest committed scene.

    A task without any version gets its template copied into ``w000`` first (never over an existing file);
    Houdini then opens w000, sets the task and saves w001 right away.
    """
    folder = Path(folder)
    latest = latest_ok(folder)
    created = False

    if latest is None:
        source, origin = template_hip(project_path, ref.task, bundled)
        if source is None:
            raise WorkError(f"Aucun template Houdini pour la tache {ref.task}")
        reserved = reserve_version(
            folder,
            ref,
            author=author,
            host=host,
            comment="template",
            category=TASK_CATEGORY.get(ref.task.lower(), ""),
            ext=source.suffix,
            template=True,
        )
        target = Path(str(reserved["scene"]))
        try:
            with source.open("rb") as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
        except OSError as exc:
            abort_version(folder, "w000")
            raise WorkError(f"Copie du template impossible : {exc}") from exc
        commit_version(folder, "w000")
        created = True
        log.info("Work template copied: %s -> %s (%s)", source, target, origin)
        latest = latest_ok(folder)

    if latest is None:
        raise WorkError(f"Version w000 illisible dans {folder}")
    return {
        "scene": latest["scene"],
        "version": latest["version"],
        "created_template": created,
        "folder": _posix(folder),
    }


def identify(path: str | Path) -> Document | None:
    """Task of an opened scene ``.../wNNN.<ext>`` from its manifest.

    None when the file is not a FLUX Work version (a free scene).
    """
    path = Path(path)
    if path.suffix.lower() not in SCENE_EXTS or not re.match(r"^w\d{3,}$", path.stem):
        return None
    manifest = _read_json(path.with_suffix(".json"))
    if not manifest or not manifest.get("task"):
        return None

    work: Document = {}
    for field in fields(WorkRef):
        work[field.name] = manifest.get(field.name, "")
    return {
        **work,
        "version": path.stem,
        "state": manifest.get("state", ""),
        "category": manifest.get("category", ""),
        "folder": _posix(path.parent),
    }


# ── lock (indicative) ─────────────────────────────────────────────────────────


def read_lock(folder: str | Path) -> Document | None:
    """The lock of a task folder, None when it is free."""
    return _read_json(Path(folder) / LOCK_NAME)


def take_lock(folder: str | Path, *, author: str, host: str, force: bool = False) -> Document:
    """Open the task for writing.

    Held by someone else -> {ok: False, lock} unless *force* ("reprendre"): the takeover is kept in the lock
    (``taken_from``).
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    current = read_lock(folder)
    if current and not _same_holder(current, author, host) and not force:
        return {"ok": False, "lock": current}

    lock: Document = {"author": author, "host": host, "since": _now()}
    if current and not _same_holder(current, author, host):
        lock["taken_from"] = {key: current.get(key) for key in ("author", "host", "since")}
        log.warning(
            "Work lock taken over in %s: %s@%s -> %s@%s",
            folder,
            current.get("author"),
            current.get("host"),
            author,
            host,
        )
    _write_json(folder / LOCK_NAME, lock)
    return {"ok": True, "lock": lock}


def release_lock(folder: str | Path, *, author: str, host: str) -> bool:
    """Free the task.

    Only the holder releases (a stale tab of the old holder after a takeover must not free the new one).
    """
    path = Path(folder) / LOCK_NAME
    current = _read_json(path)
    if not current or not _same_holder(current, author, host):
        return False
    with contextlib.suppress(FileNotFoundError):
        path.unlink()
    return True


# ── summary ───────────────────────────────────────────────────────────────────


def task_status(folder: str | Path, *, based_on: str = "", author: str = "", host: str = "") -> Document:
    """What the HDA shows: versions, latest ok, lock, read-only flag and divergence.

    Divergence: the newest version is not the one this session loaded.
    """
    versions = list_versions(folder)
    ok = [version for version in versions if version.get("state") == STATE_OK]
    latest = str(ok[-1]["version"]) if ok else ""
    lock = read_lock(folder)
    return {
        "folder": _posix(Path(folder)),
        "versions": versions,
        "latest": latest,
        "has_template": any(version["version"] == "w000" for version in ok),
        "lock": lock,
        "read_only": bool(lock) and not _same_holder(lock or {}, author, host),
        "diverged": bool(based_on) and bool(latest) and latest != based_on,
    }


# ── helpers ───────────────────────────────────────────────────────────────────


def _first_file(folder: Path, stem: str, exts: tuple[str, ...]) -> Path | None:
    for ext in exts:
        path = folder / (stem + ext)
        if path.is_file():
            return path
    return None


def _scene_of(folder: Path, version: str) -> Path | None:
    """The scene file of *version*, whatever software wrote it."""
    return _first_file(folder, version, SCENE_EXTS)


def _number(version: str) -> int:
    match = re.match(r"^w(\d{3,})$", version or "")
    if not match:
        raise WorkError(f"Version invalide : {version!r}")
    return int(match.group(1))


def _same_holder(lock: Document, author: str, host: str) -> bool:
    return lock.get("author") == author and lock.get("host") == host


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _posix(path: Path) -> str:
    return str(path).replace("\\", "/")


def _read_json(path: Path) -> Document | None:
    """The JSON object of *path*, None when it is missing, unreadable or not an object."""
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return cast("Document", data) if isinstance(data, dict) else None


def _write_json(path: Path, data: Document) -> None:
    """Replace *path* in one step (temporary file then rename)."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)
