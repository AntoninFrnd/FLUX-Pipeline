# core/publish_store/copy_limits.py — caps on the source -> vNNN publish copy.
#
# Measured 2026-10-22 on the school share: heavy publishes started together are the
# only load that saturates the server. Two per-machine settings (Parametres avances):
#   * FLUX_PUBLISH_MAX_PARALLEL : publish copies running at once in this backend
#     (default 10); the next ones wait their turn.
#   * FLUX_PUBLISH_MAX_MBPS     : throughput cap per copy in MB/s (0 = off, default).
#     Off keeps shutil.copy2 (fastest path, server-side copy when both ends are on
#     the share); on switches to a chunked copy that sleeps to stay under the cap.
# Only the network-heavy copy goes through here; LIVE is derived from vNNN on the
# share (live_pointer.write_live) and stays a plain copy2. No cross-machine
# coordination (no lock file on the share).

from __future__ import annotations

import os
import shutil
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

DEFAULT_MAX_PARALLEL = 10
_CHUNK = 4 * 1024 * 1024

_cond = threading.Condition()
_active = 0
_waiting = 0


def max_parallel() -> int:
    """Publish copies allowed at once on this machine, never less than one."""
    try:
        value = int(float(os.environ.get("FLUX_PUBLISH_MAX_PARALLEL", DEFAULT_MAX_PARALLEL)))
    except ValueError:
        value = DEFAULT_MAX_PARALLEL
    return max(1, value)


def max_mbps() -> float:
    """Throughput cap of one copy in MB/s, 0 when off."""
    try:
        value = float(os.environ.get("FLUX_PUBLISH_MAX_MBPS", "0"))
    except ValueError:
        value = 0.0
    return max(0.0, value)


def status() -> dict[str, int | float]:
    """Copies running / waiting in this backend (for the UI)."""
    with _cond:
        return {"active": _active, "waiting": _waiting, "max_parallel": max_parallel(), "max_mbps": max_mbps()}


@contextmanager
def slot() -> Generator[None, None, None]:
    """Hold one of the max_parallel() copy slots.

    The limit is re-read each time, so a new value from the settings page applies to the next copies
    without a restart.
    """
    global _active, _waiting
    with _cond:
        _waiting += 1
        try:
            while _active >= max_parallel():
                _cond.wait()
        finally:
            _waiting -= 1
        _active += 1
    try:
        yield
    finally:
        with _cond:
            _active -= 1
            _cond.notify_all()


def copy_file(source: Path, target: Path) -> None:
    """Copy one file inside a slot, under the throughput cap."""
    with slot():
        _copy_function()(source, target)


def copy_tree(source: Path, target: Path) -> None:
    """Copy a folder inside a single slot, under the throughput cap."""
    with slot():
        shutil.copytree(source, target, copy_function=_copy_function())


def _copy_function() -> Callable[[str | Path, str | Path], object]:
    mbps = max_mbps()
    if mbps <= 0:
        return shutil.copy2

    def capped_copy(source: str | Path, target: str | Path) -> str:
        return _throttled_copy(str(source), str(target), mbps)

    return capped_copy


def _throttled_copy(source: str, target: str, mbps: float) -> str:
    """Chunked copy that sleeps whenever it runs ahead of the cap."""
    rate = mbps * 1024 * 1024
    start = time.monotonic()
    copied = 0
    with open(source, "rb") as reader, open(target, "wb") as writer:
        while True:
            chunk = reader.read(_CHUNK)
            if not chunk:
                break
            writer.write(chunk)
            copied += len(chunk)
            ahead = copied / rate - (time.monotonic() - start)
            if ahead > 0:
                time.sleep(ahead)
    shutil.copystat(source, target)
    return target
