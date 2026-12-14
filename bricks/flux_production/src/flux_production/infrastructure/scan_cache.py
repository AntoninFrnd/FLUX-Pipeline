"""Short-lived, single-flight cache of the production read.

The production read (planning + publish events + full disk scan) is the heaviest request FLUX makes against the
share. When many windows refresh at once the scans stacked up in the backend (5-19 s measured, 2026-10-22).
This cache:
  * shares one computation between concurrent callers of the same project (single-flight);
  * reuses the result for TTL_SECONDS (changes made on other machines show up within that delay);
  * drops everything as soon as this process writes something (invalidate_all, called by the backend after any
    mutating request), so a local create / publish / rename is visible on the very next read.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

TTL_SECONDS = 1.0

Result = dict[str, Any]

_generation = 0
# project -> (generation, monotonic time, result, etag)
_results: dict[str, tuple[int, float, Result, str]] = {}
# project -> (generation, task) of the computation in flight
_inflight: dict[str, tuple[int, asyncio.Future[tuple[Result, str]]]] = {}


def invalidate_all() -> None:
    """Forget every cached result; computations in flight are not reused either."""
    global _generation
    _generation += 1
    _results.clear()


async def get(project: str, compute: Callable[[], Awaitable[Result]]) -> tuple[Result, str]:
    """(result, etag) of *project*, computed at most once at a time."""
    key = project.lower()
    generation = _generation

    hit = _results.get(key)
    if hit is not None and hit[0] == generation and time.monotonic() - hit[1] < TTL_SECONDS:
        return hit[2], hit[3]

    running = _inflight.get(key)
    if running is None or running[0] != generation:
        running = (generation, asyncio.ensure_future(_compute_and_keep(key, generation, compute)))
        _inflight[key] = running

    # shield: a client that disconnects must not cancel the shared computation.
    return await asyncio.shield(running[1])


def etag_for(result: Result) -> str:
    """Weak ETag of a result (content hash)."""
    raw = json.dumps(result, sort_keys=True, default=str, separators=(",", ":"))
    return f'W/"{hashlib.sha1(raw.encode()).hexdigest()[:16]}"'


async def _compute_and_keep(key: str, generation: int, compute: Callable[[], Awaitable[Result]]) -> tuple[Result, str]:
    try:
        result = await compute()
        etag = etag_for(result)
        # Not kept when a write invalidated the cache meanwhile.
        if _generation == generation:
            _results[key] = (generation, time.monotonic(), result, etag)
        return result, etag
    finally:
        current = _inflight.get(key)
        if current is not None and current[0] == generation:
            _inflight.pop(key, None)


def reset_for_tests() -> None:
    """Back to the state of a fresh process (tests only)."""
    global _generation
    _generation = 0
    _results.clear()
    _inflight.clear()
