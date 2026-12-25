# json_files.py — JSON and JSON Lines files on a shared drive, safe for several workstations.
#
# Every FLUX file write goes through here: a JSON document is written to a temp file then renamed
# (never a half-written production.json on the share), and a JSONL log is appended in one write
# under a lock held across threads AND machines. Reads never raise: a missing or broken file reads
# as empty, and that thread's next write of the file is then refused: written back from an empty answer, it
# would erase everything. Code that can report the problem itself reads with read_json_for_update, which
# raises. A short in-process cache absorbs bursts of reads of the same file.

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, cast

from flux_runtime.files import read_shared_text, replace_text, retry_refused
from flux_runtime.logs import get_logger

log = get_logger(__name__)

# JSON content is whatever the file holds: callers check the shape they expect.
JsonDocument = dict[str, Any] | list[Any]
JsonEntry = dict[str, Any]
StatSignature = tuple[int, int]

CACHE_TTL_S: float = 3.0
LOCK_RETRY_S = 0.01
EMPTY_FILE_BYTES = 4  # "{}" or "[]" and a line end


class BrokenJsonError(OSError):
    """The file is there and readable, but it is not valid JSON."""


# ── Reading ────────────────────────────────────────────────────────────────────


def read_json(path: Path | str) -> JsonDocument:
    """The parsed JSON file, or {} when it is missing, unreadable or not valid JSON."""
    try:
        return read_json_for_update(path)
    except OSError:
        _unread_paths().add(str(path))
        return {}


def read_json_for_update(path: Path | str) -> JsonDocument:
    """The parsed JSON file, {} when missing or empty; OSError when it stays refused, BrokenJsonError when broken.

    For a caller that writes the document back: an unreadable file taken for an empty one would be erased.
    """
    data: JsonDocument = {}
    try:
        text = read_shared_text(path)
        if text.strip():
            data = json.loads(text)
    except FileNotFoundError:
        pass
    except ValueError as exc:
        raise BrokenJsonError(f"{Path(path).name} est abime : il n'est ni lu ni remplace") from exc

    _unread_paths().discard(str(path))
    return data


def read_jsonl(path: Path | str) -> list[JsonEntry]:
    """The entries of a JSONL log, oldest first; [] when the file is missing.

    A legacy JSON array file is read whole. A torn line (a crash in the middle of an append) and
    any line that is not an object are skipped, so one bad line never empties the feed.
    """
    try:
        text = read_shared_text(path)
    except FileNotFoundError:
        text = ""
    except OSError:
        _unread_paths().add(str(path))
        return []
    _unread_paths().discard(str(path))

    stripped = text.lstrip()
    if not stripped:
        return []
    if stripped.startswith("["):
        return _parse_legacy_array(text)

    entries: list[JsonEntry] = []
    for line in text.splitlines():
        entry = _parse_entry(line)
        if entry is not None:
            entries.append(entry)
    return entries


# ── Writing ────────────────────────────────────────────────────────────────────


def write_json(path: Path | str, data: JsonDocument, indent: int = 2) -> bool:
    """Write `data` atomically (temp file, then rename). False when it failed, or when the file could not be read."""
    try:
        text = json.dumps(data, ensure_ascii=False, indent=indent)
    except (TypeError, ValueError):
        return False
    return _write_atomically(path, text)


def write_jsonl(path: Path | str, entries: Sequence[JsonEntry]) -> bool:
    """Rewrite a whole JSONL log atomically: for rotation and the legacy migration, not per event."""
    try:
        text = _jsonl_text(entries)
    except (TypeError, ValueError):
        return False
    return _write_atomically(path, text)


def append_jsonl(path: Path | str, entries: Sequence[JsonEntry]) -> bool:
    """Append `entries` to a JSONL log in one write, under the cross-machine append lock.

    A file still holding a legacy JSON array is converted to JSONL (old entries + new ones) the
    first time, under the same lock, so a racing append is never lost.
    """
    if not entries:
        return True
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    with append_lock(path):
        try:
            if _is_legacy_array(path):
                legacy = read_json_for_update(path)
                old_entries = legacy if isinstance(legacy, list) else []
                return write_jsonl(path, [*old_entries, *entries])

            with open(path, "a", encoding="utf-8") as stream:
                stream.write(_jsonl_text(entries))
        except OSError:
            return False
        invalidate_cache(path)
        return True


@contextmanager
def append_lock(path: Path | str) -> Generator[None, None, None]:
    """Hold the append lock of `path`: one writer at a time, across threads and workstations.

    Appending in mode "a" is not atomic across handles on Windows, so writers take an OS lock on a
    "<file>.lock" companion (msvcrt on Windows, fcntl elsewhere) plus an in-process lock.
    """
    lock_path = Path(f"{path}.lock")
    with suppress(OSError):  # open() below reports the real problem
        lock_path.parent.mkdir(parents=True, exist_ok=True)

    with _IN_PROCESS_APPEND_LOCK, retry_refused(lambda: open(lock_path, "a+")) as lock_file:
        _lock_file(lock_file)
        try:
            yield
        finally:
            _unlock_file(lock_file)


@dataclass(frozen=True)
class FilePrefs:
    """The prefs of a workstation in one JSON file (the command line of a brick running on its own)."""

    path: Path

    def get(self, key: str) -> object:
        """The value under *key*, None when there is none."""
        stored = read_json(self.path)
        return stored.get(key) if isinstance(stored, dict) else None

    def set(self, key: str, value: object) -> None:
        """Store *value* under *key*; raises OSError when the file could not be read or written."""
        stored = read_json_for_update(self.path)
        prefs = stored if isinstance(stored, dict) else {}
        prefs[key] = value
        if not write_json(self.path, prefs):
            raise OSError(f"Ecriture de {self.path.name} impossible")


# ── Change detection, for HTTP ETags ───────────────────────────────────────────


def stat_sig(path: Path | str) -> StatSignature | None:
    """(mtime_ns, size) from one stat(), or None when the file is missing."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def sig_token(sig: StatSignature | None) -> str | None:
    """A short ETag token for a stat signature, None for a missing file."""
    if sig is None:
        return None
    mtime_ns, size = sig
    return f"{mtime_ns:x}-{size:x}"


def file_validator(path: Path | str) -> str | None:
    """A weak validator of `path` from one stat(), without reading the file.

    Weak on purpose: on a share with a coarse mtime two writes of the same size in one tick share a
    token. The append-only logs only grow, so their size alone already tells a change.
    """
    return sig_token(stat_sig(path))


# ── Short in-process read cache ────────────────────────────────────────────────
# Per backend process only: another workstation's write is seen at most CACHE_TTL_S late, which is
# fine for polled feeds.


def cached_read_json(
    path: Path | str,
    *,
    sig: StatSignature | None = None,
    ttl: float = CACHE_TTL_S,
    reader: Callable[[Path | str], JsonDocument] | None = None,
) -> JsonDocument:
    """`reader(path)` (read_json by default), served from the cache when the file has not changed.

    Without `sig`, an entry younger than `ttl` is returned without touching the disk. With `sig`
    (a stat the caller already made for its ETag), an entry with another signature is re-read even
    inside the ttl. The result is a shallow copy: callers may sort or append to it.
    """
    read = reader or read_json
    key = str(path)
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)

    if sig is None:
        if entry is not None and now < entry.expires:
            return _shallow_copy(entry.data)
        sig = stat_sig(path)

    # Same signature as the cached entry: the file did not change, no read.
    data = entry.data if entry is not None and entry.sig == sig else read(path)
    if not data and sig is not None and sig[1] > EMPTY_FILE_BYTES:
        # Refused or broken file, not an empty one: kept in the cache, it would stay empty until the next write.
        return data

    with _CACHE_LOCK:
        _CACHE[key] = _CacheEntry(now + ttl, sig, data)
    return _shallow_copy(data)


def cached_read_jsonl(
    path: Path | str, *, sig: StatSignature | None = None, ttl: float = CACHE_TTL_S
) -> list[JsonEntry]:
    """The cached form of read_jsonl."""
    data = cached_read_json(path, sig=sig, ttl=ttl, reader=read_jsonl)
    return data if isinstance(data, list) else []


def invalidate_cache(path: Path | str | None = None) -> None:
    """Forget the cached read of `path`, or of every file when `path` is None."""
    with _CACHE_LOCK:
        if path is None:
            _CACHE.clear()
        else:
            _CACHE.pop(str(path), None)


class _ThreadReads(threading.local):
    """The failed reads of one thread: each thread gets its own set."""

    def __init__(self) -> None:
        self.unread: set[str] = set()


class _CacheEntry:
    __slots__ = ("data", "expires", "sig")

    def __init__(self, expires: float, sig: StatSignature | None, data: JsonDocument) -> None:
        self.expires = expires
        self.sig = sig
        self.data = data


_CACHE: dict[str, _CacheEntry] = {}
_CACHE_LOCK = threading.Lock()
_THIS_THREAD = _ThreadReads()
_IN_PROCESS_APPEND_LOCK = threading.Lock()


def _shallow_copy(data: JsonDocument) -> JsonDocument:
    # Only the top container is copied: entries are read-only on the cached paths.
    if isinstance(data, list):
        return list(data)
    return dict(data)


# ── File helpers ───────────────────────────────────────────────────────────────


def _unread_paths() -> set[str]:
    """The files whose last read by this thread failed: what it knows of them is wrong."""
    return _THIS_THREAD.unread


def _write_atomically(path: Path | str, text: str) -> bool:
    if str(path) in _unread_paths():
        # Refused once: the next read, or a second write that does not depend on a read, goes through.
        _unread_paths().discard(str(path))
        log.error("%s could not be read just before: not replaced, its content would be lost", path)
        return False

    try:
        replace_text(path, text)
    except OSError:
        return False
    invalidate_cache(path)
    return True


def _jsonl_text(entries: Sequence[JsonEntry]) -> str:
    lines = [json.dumps(entry, ensure_ascii=False) + "\n" for entry in entries]
    return "".join(lines)


def _parse_entry(line: str) -> JsonEntry | None:
    line = line.strip()
    if not line:
        return None
    try:
        entry = json.loads(line)
    except json.JSONDecodeError:
        return None
    return cast("JsonEntry", entry) if isinstance(entry, dict) else None


def _parse_legacy_array(text: str) -> list[JsonEntry]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    return cast("list[JsonEntry]", data) if isinstance(data, list) else []


def _is_legacy_array(path: Path) -> bool:
    """True when the file exists and starts with "[": a log written before JSONL."""
    try:
        with retry_refused(lambda: open(path, "rb")) as stream:
            head = stream.read(64)
    except FileNotFoundError:
        return False
    return head.lstrip().startswith(b"[")


# ── OS file locks ──────────────────────────────────────────────────────────────

if sys.platform == "win32":
    import msvcrt

    def _lock_file(lock_file: IO[str]) -> None:
        # One byte at offset 0 (allowed past the end of file on Windows), retried until held.
        while True:
            try:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(LOCK_RETRY_S)

    def _unlock_file(lock_file: IO[str]) -> None:
        with suppress(OSError):
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock_file(lock_file: IO[str]) -> None:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)

    def _unlock_file(lock_file: IO[str]) -> None:
        with suppress(OSError):
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
