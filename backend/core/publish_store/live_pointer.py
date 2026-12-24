# live_pointer.py: every version is kept in its vNNN/ folder, and live/ stands for the newest one, or for the one
# somebody locked it on (live_lock.py).
#
# Inside one publish folder <dest> (the {variant} folder):
#   vNNN/<base>_vNNN<ext>         the version, written once, never overwritten;
#                                 a frame sequence is the frames of its pattern inside vNNN/
#   vNNN/~flux_tmp_writing<ext>   a software is writing this version in place: it is not a version yet
#   live/<base>_live<ext>         LIVE, one per extension, in one of three forms:
#     layer  (.usd .usda .usdc)   ~1 KB USD layer that sublayers the version (usd_pointer.py)
#     copy   (other single files) full copy of the version + sidecar <base>_live<ext>.flux.json
#     link   (heavy file, sequence, .vdb) no data: live/<base>_live<ext>.link, JSON path of the version
# "target" is relative to live/ ("../v003/<file>" or "../v003/" for a sequence).
#
# A task published in one file per element adds the element after the version (<base>_v003_hero01.usd): everywhere
# here <ext> is then "_hero01.usd", and each element has its own LIVE.
#
# What a reader can count on:
#   * LIVE never goes back to an older version, even when two machines publish at once (lock file in live/);
#   * its label never names another version than its data: after a crash in between, the data tells its version;
#   * a locked LIVE is moved by no publish: who, when and why are noted in the LIVE itself, for every extension;
#   * a copy cut short is refused, and a LIVE that would lose the USD metadata of its version is not written.
#
# Form of LIVE (first match wins): size > storage.live_link_threshold_gb (non USD) -> link; sequence or .vdb ->
# link; project override storage.live_mode[<ext>]; USD layer -> layer; anything else -> copy.

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypedDict, cast

from flux_naming.naming import format_version, parse_version
from flux_runtime.files import read_shared_text, retry_refused
from flux_runtime.json_files import append_lock, write_json
from flux_runtime.logs import get_logger

from core.constants import DEFAULT_PADDING, JSON_PROJECT, LIVE_LABEL
from core.project_setup import setup_path
from core.publish_store import copy_limits, usd_pointer

log = get_logger(__name__)

MODE_LAYER = "layer"
MODE_COPY = "copy"
MODE_LINK = "link"
MODES = (MODE_LAYER, MODE_COPY, MODE_LINK)

USD_EXTS = (".usd", ".usda", ".usdc", ".usdz")
LAYER_EXTS = (".usd", ".usda", ".usdc")  # .usdz is a package, never a pointer layer
SEQUENCE_ONLY_EXTS = (".vdb",)
COMPOUND_EXTS = (".bgeo.sc", ".bgeo.gz", ".geo.sc", ".geo.gz")

LINK_SUFFIX = ".link"
META_SUFFIX = ".flux.json"
TMP_PREFIX = "~flux_tmp_"  # hidden from every listing
LOCK_NAME = f"{TMP_PREFIX}live"  # append_lock adds ".lock"
WRITING_NAME = f"{TMP_PREFIX}writing"
LAYERED = "_layered"  # stands for the extension of a USD in several layers, which is not known when it is reserved

DEFAULT_LINK_THRESHOLD_GB = 2.0
MAX_VERSION_TRIES = 10000
REPLACE_ATTEMPTS = 3
REPLACE_DELAY_S = 0.5


class LiveInfo(TypedDict):
    """The LIVE of one extension."""

    mode: str
    path: Path  # the LIVE file, or the .link
    target: Path  # the file or folder to load
    version: str | None  # vNNN, None when it is not known
    origin: Path | None  # the version LIVE stands for, which may have been deleted since


@dataclass(frozen=True)
class LiveLock:
    """Why LIVE no longer follows the publishes. The same in every LIVE of the folder."""

    version: str
    by: str
    at: str  # ISO UTC
    reason: str


@dataclass(frozen=True)
class VersionFile:
    """One extension of one version: the file to load, or its folder for a sequence.

    Without a path the version has no such file, and `move_lives` removes the LIVE of the extension.
    """

    ext: str
    version: str
    path: Path | None


@dataclass(frozen=True)
class _PreparedLive:
    """A LIVE written beside the current one, ready to replace it."""

    path: Path
    ext: str
    mode: str
    notes: dict[str, str]


# ── A version written in place ─────────────────────────────────────────────────


def start_version(folder: Path, ext: str) -> bool:
    """Mark the version of *ext* in this vNNN/ as not finished; False when another writer already has it.

    The mark is a file, so every machine reads it. `write_live` removes it once the version is whole. A writer that
    crashed leaves it: its half version is never taken, and the next ones get the numbers after it.
    """
    try:
        with open(_writing_mark(folder, ext), "x", encoding="utf-8") as mark:
            mark.write(utc_now())
    except FileExistsError:
        return False
    return True


def is_unfinished(folder: Path, ext: str) -> bool:
    """True while the version of *ext* in this vNNN/ is being written, or when its writer crashed."""
    if ext.lower() in LAYER_EXTS and _writing_mark(folder, LAYERED).exists():
        return True
    return _writing_mark(folder, ext).exists()


def finish_version(folder: Path, ext: str) -> None:
    """The version of *ext* in this vNNN/ is whole, or gone."""
    _writing_mark(folder, ext).unlink(missing_ok=True)
    if ext.lower() in LAYER_EXTS:
        _writing_mark(folder, LAYERED).unlink(missing_ok=True)


def _writing_mark(folder: Path, ext: str) -> Path:
    return folder / f"{WRITING_NAME}{ext.lower()}"


# ── Writing ────────────────────────────────────────────────────────────────────


def write_version(
    source: Path, dest: Path, base: str, ext: str, first_ver: int, padding: int = DEFAULT_PADDING
) -> tuple[Path, int]:
    """Write *source* as a new vNNN/<base>_vNNN<ext> (file, or folder of frames).

    The copy is made beside, checked, then renamed to the first free number from *first_ver*: a version is
    whole or absent, and never overwrites another.
    """
    dest.mkdir(parents=True, exist_ok=True)
    with _temporary(dest, ext) as copy:
        if source.is_dir():
            copy_limits.copy_tree(source, copy)
        else:
            copy_limits.copy_file(source, copy)
        _check_whole(source, copy)
        return _claim_version(copy, dest, base, ext, max(first_ver, 1), padding)


def write_live(
    dest: Path,
    base: str,
    ext: str,
    version_path: Path,
    ver: int,
    mode: str,
    *,
    user: str = "",
    padding: int = DEFAULT_PADDING,
    pattern: str | None = None,
    layer_target: str | None = None,
) -> Path | None:
    """Make LIVE of *ext* stand for an already written version.

    Returns the LIVE path (the .link for a link), or None when it could not be written, for example open in a
    software: the version stays valid, LIVE is just behind. When a newer version is already LIVE (a colleague was
    faster), it stays. A locked LIVE stays too, and the answer is None: `read_lock` says why. *layer_target* overrides
    the sublayer: a path relative to *dest* (root of a layered folder).
    """
    version_file = dest / layer_target if layer_target else version_path
    notes = _notes(dest, format_version(ver, padding), version_file, user)
    if pattern and mode == MODE_LINK:
        notes["pattern"] = pattern

    folder = live_dir(dest)
    try:
        if not version_file.exists():
            raise FileNotFoundError(f"missing version {version_file}")
        finish_version(version_dir(dest, ver, padding), ext)
        folder.mkdir(parents=True, exist_ok=True)

        # The slow part, copying, stays outside the lock.
        with _temporary(folder, ext) as prepared:
            _prepare(prepared, version_file, mode, notes)
            with _live_lock(folder):
                lock = read_lock(dest)
                if lock is not None:
                    log.info("%s published, live stays on %s, locked by %s", notes["version"], lock.version, lock.by)
                    return None
                newer = _newer_live(dest, base, ext, ver)
                if newer is not None:
                    log.info("LIVE of %s%s stays on %s, newer than v%s", base, ext, newer["version"], ver)
                    return newer["path"]
                return _install(prepared, dest, base, ext, mode, notes)
    except OSError as exc:
        log.warning("LIVE not updated for %s%s (version %s kept): %s", base, ext, notes["version"], exc)
        return None


def move_lives(
    dest: Path, base: str, choose: Callable[[], list[VersionFile]], lock: LiveLock | None, user: str
) -> None:
    """Make LIVE stand for the versions of *choose*, all of them or none, noting *lock* in each.

    Raises OSError when one cannot be written (open in a software): the ones already moved are put back.
    """
    folder = live_dir(dest)
    folder.mkdir(parents=True, exist_ok=True)
    while True:
        versions = choose()
        # As for a publish, the copies are made before the lock. A publish may land meanwhile: then all starts again.
        with _temporary(folder, "") as workspace:
            workspace.mkdir()
            prepared: list[_PreparedLive] = []
            removed: list[str] = []
            for version in versions:
                if version.path is None:
                    removed.append(version.ext)
                else:
                    prepared.append(_prepare_move(workspace, dest, base, version, version.path, lock, user))
            with _live_lock(folder):
                if choose() == versions:
                    _install_all(prepared, removed, workspace, dest, base)
                    return


# ── Reading ────────────────────────────────────────────────────────────────────


def read_live(dest: Path, base: str, ext: str) -> LiveInfo | None:
    """Describe the LIVE of *base* for *ext*, None when there is none that can be loaded."""
    data = _read_data_live(dest, base, ext)
    link = _read_link_live(dest, base, ext)
    if data is None or link is None:
        return data or link

    # Both exist after a crash or a locked file: the newest version wins, never a file date.
    return link if _number(link) >= _number(data) else data


def read_lock(dest: Path) -> LiveLock | None:
    """The lock on the LIVE of a publish folder, None when it follows the publishes.

    One locked LIVE is enough: after a crash half-way, nothing moves until somebody locks or unlocks again.
    Raises OSError when a LIVE stays refused, which must not pass for "no lock".
    """
    locks: list[LiveLock] = []
    folder = live_dir(dest)
    if not folder.is_dir():
        return None
    for path in folder.iterdir():
        notes = _notes_of(path)
        if notes.get("lock_version"):
            locks.append(
                LiveLock(
                    version=notes["lock_version"],
                    by=notes.get("lock_by", ""),
                    at=notes.get("lock_at", ""),
                    reason=notes.get("lock_reason", ""),
                )
            )
    return max(locks, key=lambda lock: lock.at, default=None)


def read_link(path: Path) -> dict[str, Any] | None:
    """The content of a .link file, None when it is broken."""
    link = _read_json_object(path)
    return link if link.get("target") else None


def link_target(path: Path) -> Path | None:
    """The file or sequence folder a .link names, None when the link is broken."""
    link = read_link(path)
    if link is None:
        return None
    target = Path(os.path.normpath(path.parent / str(link["target"]).rstrip("/\\")))
    return target if target.exists() else None


# ── Form of LIVE ───────────────────────────────────────────────────────────────


def classify(ext: str, size_bytes: int, *, is_sequence: bool = False, settings: dict[str, Any] | None = None) -> str:
    """The form LIVE takes for a version (rules at the top of this file)."""
    settings = settings or {}
    ext = ext.lower()
    threshold = settings.get("live_link_threshold_gb", DEFAULT_LINK_THRESHOLD_GB)
    if ext not in USD_EXTS and size_bytes > threshold * 1024**3:
        return MODE_LINK
    if is_sequence or ext in SEQUENCE_ONLY_EXTS:
        return MODE_LINK

    override = settings.get("live_mode", {}).get(ext)
    if override and (override != MODE_LAYER or ext in LAYER_EXTS):
        return override
    return MODE_LAYER if ext in LAYER_EXTS else MODE_COPY


def load_storage_settings(start: Path) -> dict[str, Any]:
    """storage.live_mode and live_link_threshold_gb of the nearest project.json, from *start* upwards.

    Missing or invalid values take the defaults. live_mode maps an extension to a form ({".abc": "link"}).
    """
    storage = _project_storage(start)

    modes: dict[str, str] = {}
    stored_modes = storage.get("live_mode")
    if isinstance(stored_modes, dict):
        for ext, mode in cast("dict[str, object]", stored_modes).items():
            if mode in MODES:
                modes["." + ext.lstrip(".").lower()] = str(mode)

    threshold = storage.get("live_link_threshold_gb")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or threshold <= 0:
        threshold = DEFAULT_LINK_THRESHOLD_GB
    return {"live_mode": modes, "live_link_threshold_gb": float(threshold)}


def path_size(path: Path) -> int:
    """Size of a file, or the sum of the files of a folder."""
    if path.is_file():
        return path.stat().st_size
    total = 0
    for entry in path.rglob("*"):
        if entry.is_file():
            total += entry.stat().st_size
    return total


# ── Names ──────────────────────────────────────────────────────────────────────


def full_ext(name: str) -> str:
    """Extension of *name* including compound ones ('a.bgeo.sc' -> '.bgeo.sc')."""
    for ext in COMPOUND_EXTS:
        if name.lower().endswith(ext) and len(name) > len(ext):
            return name[-len(ext) :]
    return Path(name).suffix


def parse_published_name(name: str) -> tuple[str, str, str]:
    """Split a publish folder entry into (stem, ext, role).

    role is 'meta' for a '.flux.json' sidecar, 'link' for a '.link' pointer, 'data' otherwise. For meta and link,
    stem and ext describe the LIVE they belong to ('x_live.abc.link' -> ('x_live', '.abc', 'link')).
    """
    role = "data"
    inner = name
    if name.lower().endswith(META_SUFFIX):
        role, inner = "meta", name[: -len(META_SUFFIX)]
    elif name.lower().endswith(LINK_SUFFIX):
        role, inner = "link", name[: -len(LINK_SUFFIX)]
    ext = full_ext(inner)
    stem = inner[: -len(ext)] if ext else inner
    return stem, ext, role


def is_temp_name(name: str) -> bool:
    """True for a file being written and for the lock of live/."""
    return name.startswith(TMP_PREFIX)


def live_dir(dest: Path) -> Path:
    """The live/ folder of a publish folder."""
    return dest / LIVE_LABEL


def version_dir(dest: Path, ver: int, padding: int = DEFAULT_PADDING) -> Path:
    """The vNNN/ folder of a version."""
    return dest / format_version(ver, padding)


def version_file(dest: Path, base: str, ver: int, ext: str, padding: int = DEFAULT_PADDING) -> Path:
    """The file of a version."""
    label = format_version(ver, padding)
    return dest / label / f"{base}_{label}{ext}"


def live_path(dest: Path, base: str, ext: str) -> Path:
    """The LIVE file of *ext* (layer or copy)."""
    return live_dir(dest) / f"{base}_{LIVE_LABEL}{ext}"


def meta_path(dest: Path, base: str, ext: str) -> Path:
    """The sidecar that names the version of a copied LIVE."""
    return live_dir(dest) / f"{base}_{LIVE_LABEL}{ext}{META_SUFFIX}"


def link_path(dest: Path, base: str, ext: str) -> Path:
    """The .link that replaces the LIVE file of a heavy version."""
    return live_dir(dest) / f"{base}_{LIVE_LABEL}{ext}{LINK_SUFFIX}"


def rel_from_live(dest: Path, target: Path) -> str:
    """Forward-slash path of *target* relative to live/ ('../v003/x.abc', '../v003/')."""
    rel = os.path.relpath(target, live_dir(dest)).replace("\\", "/")
    return rel + ("/" if target.is_dir() else "")


# ── Steps of a write ───────────────────────────────────────────────────────────


def _claim_version(copy: Path, dest: Path, base: str, ext: str, ver: int, padding: int) -> tuple[Path, int]:
    for number in range(ver, ver + MAX_VERSION_TRIES):
        target = version_file(dest, base, number, ext, padding)
        if target.exists() or is_unfinished(target.parent, ext):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.rename(copy, target)  # Windows refuses it when the target appeared meanwhile
        except FileExistsError:
            continue
        return target, number
    raise OSError(f"No free version slot for {base}{ext} in {dest}")


def _notes(dest: Path, label: str, version_file: Path, user: str) -> dict[str, str]:
    """What LIVE says of its version."""
    return {
        "version": label,
        "target": rel_from_live(dest, version_file),
        "published_at": utc_now(),
        "user": user or "",
    }


def utc_now() -> str:
    """The date written in a LIVE."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")  # noqa: UP017 - Maya 2024 runs Python 3.10


def _prepare_move(
    workspace: Path, dest: Path, base: str, version: VersionFile, source: Path, lock: LiveLock | None, user: str
) -> _PreparedLive:
    notes = _notes(dest, version.version, source, user)
    if lock is not None:
        notes.update(lock_version=lock.version, lock_by=lock.by, lock_at=lock.at, lock_reason=lock.reason)

    # The frame pattern is known to the writer only: it is the one of the current .link, for another version.
    current = _read_json_object(link_path(dest, base, version.ext))
    if current.get("pattern") and current.get("version"):
        notes["pattern"] = str(current["pattern"]).replace(str(current["version"]), version.version)

    path = workspace / f"{LIVE_LABEL}{version.ext}"
    is_sequence = source.is_dir()
    size = 0 if is_sequence else path_size(source)
    settings = load_storage_settings(dest)
    mode = classify(full_ext(path.name), size, is_sequence=is_sequence, settings=settings)
    if mode != MODE_LINK:
        notes.pop("pattern", None)

    _prepare(path, source, mode, notes)
    return _PreparedLive(path, version.ext, mode, notes)


def _install_all(prepared: list[_PreparedLive], removed: list[str], workspace: Path, dest: Path, base: str) -> None:
    moved: list[tuple[Path, Path | None]] = []
    try:
        for live in prepared:
            previous = _keep_live(dest, base, live.ext, workspace)
            _install(live.path, dest, base, live.ext, live.mode, live.notes)
            moved += previous
            # A publish can do without its .flux.json, a lock cannot: that is where it is written.
            if live.mode == MODE_COPY and _read_json_object(meta_path(dest, base, live.ext)) != live.notes:
                raise OSError(f"The .flux.json of {base}{live.ext} could not be written")
        for ext in removed:
            for path, kept in _keep_live(dest, base, ext, workspace):
                path.unlink(missing_ok=True)
                moved.append((path, kept))
    except OSError:
        for path, kept in moved:
            _put_back(path, kept)
        raise


def _keep_live(dest: Path, base: str, ext: str, workspace: Path) -> list[tuple[Path, Path | None]]:
    """Every file the LIVE of *ext* can be made of, each with what `_put_back` needs."""
    kept: list[tuple[Path, Path | None]] = []
    for path in (live_path(dest, base, ext), meta_path(dest, base, ext), link_path(dest, base, ext)):
        kept.append((path, _keep(path, workspace)))
    return kept


def _keep(path: Path, workspace: Path) -> Path | None:
    """A second name for *path*, or a copy where the disk has no hard links; None when there is no such file."""
    if not path.exists():
        return None
    kept = _temporary_path(workspace, path.suffix)
    try:
        os.link(path, kept)
    except OSError:
        shutil.copy2(path, kept)
    return kept


def _put_back(path: Path, kept: Path | None) -> None:
    try:
        if kept is None:
            path.unlink(missing_ok=True)
        else:
            _replace_with_retry(kept, path)
    except OSError as exc:
        log.error("%s could not be put back: %s", path, exc)


def _prepare(prepared: Path, version_file: Path, mode: str, notes: dict[str, str]) -> None:
    """Write the future LIVE beside the current one."""
    if mode == MODE_LAYER:
        usd_pointer.write_pointer(prepared, version_file, notes["target"], notes)
    elif mode == MODE_COPY:
        shutil.copy2(version_file, prepared)
        _check_whole(version_file, prepared)
    else:
        prepared.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")


def _install(prepared: Path, dest: Path, base: str, ext: str, mode: str, notes: dict[str, str]) -> Path:
    """Swap the prepared LIVE in, in place of every file of the previous one, or change nothing at all."""
    data = live_path(dest, base, ext)
    sidecar = meta_path(dest, base, ext)
    link = link_path(dest, base, ext)
    final, obsolete = (link, (data, sidecar)) if mode == MODE_LINK else (data, (link, sidecar))

    # A software that holds one of the old files refuses its move: the previous LIVE is then put back whole.
    aside: list[tuple[Path, Path]] = []
    try:
        for old in obsolete:
            if old.exists():
                kept = _temporary_path(old.parent, old.suffix)
                _replace_with_retry(old, kept)
                aside.append((old, kept))
        _replace_with_retry(prepared, final)
    except OSError:
        for old, kept in aside:
            _replace_with_retry(kept, old)
        raise

    for _old, kept in aside:
        with suppress(OSError):
            kept.unlink()
    if mode == MODE_COPY and not write_json(sidecar, notes):
        log.warning("The .flux.json of %s could not be written", data)
    return final


def _newer_live(dest: Path, base: str, ext: str, ver: int) -> LiveInfo | None:
    """The current LIVE when it stands for a version above *ver* that still exists."""
    current = read_live(dest, base, ext)
    if current is None or _number(current) <= ver:
        return None
    origin = current["origin"]
    return current if origin is not None and origin.exists() else None


@contextmanager
def _live_lock(folder: Path) -> Generator[None, None, None]:
    """One writer at a time in this live/, across threads and machines; a crash frees it."""
    try:
        with append_lock(folder / LOCK_NAME):
            yield
    finally:
        # Windows refuses to delete it while someone else waits on it: the last writer removes it.
        with suppress(OSError):
            (folder / f"{LOCK_NAME}.lock").unlink()


@contextmanager
def _temporary(folder: Path, ext: str) -> Generator[Path, None, None]:
    """A path beside the final one, removed at the end when it was not moved into place."""
    path = _temporary_path(folder, ext)
    try:
        yield path
    finally:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)


def _temporary_path(folder: Path, ext: str) -> Path:
    return folder / f"{TMP_PREFIX}{uuid.uuid4().hex}{ext}"


def _check_whole(source: Path, copy: Path) -> None:
    expected = path_size(source)
    written = path_size(copy)
    if written != expected:
        raise OSError(f"Incomplete copy of {source}: {written} bytes instead of {expected}")


def _replace_with_retry(source: Path, target: Path) -> None:
    """os.replace, tried again for a moment: a software may be reading LIVE."""
    for _ in range(REPLACE_ATTEMPTS - 1):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            time.sleep(REPLACE_DELAY_S)
    os.replace(source, target)


# ── Steps of a read ────────────────────────────────────────────────────────────


def _read_data_live(dest: Path, base: str, ext: str) -> LiveInfo | None:
    data = live_path(dest, base, ext)
    if not data.is_file():
        return None

    mode = MODE_COPY
    notes = _read_json_object(meta_path(dest, base, ext))
    if not notes and full_ext(data.name).lower() in LAYER_EXTS:
        mode = MODE_LAYER
        notes = usd_pointer.read_layer_flux(data) or {}
    if not notes:
        notes = _notes_from_data(dest, base, ext)
    return _live_info(mode, data, data, notes)


def _read_link_live(dest: Path, base: str, ext: str) -> LiveInfo | None:
    link = link_path(dest, base, ext)
    target = link_target(link)
    if target is None:
        return None
    return _live_info(MODE_LINK, link, target, _read_json_object(link))


def _live_info(mode: str, path: Path, target: Path, notes: dict[str, Any]) -> LiveInfo:
    origin = Path(os.path.normpath(path.parent / str(notes["target"]))) if notes.get("target") else None
    return {"mode": mode, "path": path, "target": target, "version": notes.get("version"), "origin": origin}


def _notes_from_data(dest: Path, base: str, ext: str) -> dict[str, Any]:
    """The version a copy without its .flux.json was made from: a copy keeps the size and the date."""
    data = retry_refused(live_path(dest, base, ext).stat)
    found: dict[str, Any] = {}
    newest = 0
    for candidate in dest.glob(f"v*/{base}_v*{ext}"):
        number = parse_version(candidate.parent.name) or 0
        stat = candidate.stat()
        if number > newest and (stat.st_size, stat.st_mtime_ns) == (data.st_size, data.st_mtime_ns):
            newest = number
            found = {"version": candidate.parent.name, "target": rel_from_live(dest, candidate)}
    return found


def _notes_of(path: Path) -> dict[str, Any]:
    """What one file of live/ notes about its version, empty when it holds no notes."""
    if is_temp_name(path.name):
        return {}
    _stem, ext, role = parse_published_name(path.name)
    try:
        if role != "data":
            return _json_object(path)
        # A copy has its notes beside it: its own data is the scene of the version.
        if ext.lower() in LAYER_EXTS and not Path(f"{path}{META_SUFFIX}").exists():
            return usd_pointer.read_layer_flux(path) or {}
    except (FileNotFoundError, ValueError) as exc:
        log.warning("Unreadable %s: %s", path, exc)
    return {}


def _number(live: LiveInfo) -> int:
    return parse_version(live["version"] or "") or 0


def _project_storage(start: Path) -> dict[str, Any]:
    for folder in (start, *start.parents):
        config = setup_path(folder, JSON_PROJECT)
        if config.is_file():
            storage = _read_json_object(config).get("storage")
            return cast("dict[str, Any]", storage) if isinstance(storage, dict) else {}
    return {}


def _read_json_object(path: Path) -> dict[str, Any]:
    """The JSON object of *path*, empty when it is missing or broken."""
    try:
        return _json_object(path)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Unreadable %s: %s", path, exc)
        return {}


def _json_object(path: Path) -> dict[str, Any]:
    content = json.loads(read_shared_text(path))
    return cast("dict[str, Any]", content) if isinstance(content, dict) else {}
