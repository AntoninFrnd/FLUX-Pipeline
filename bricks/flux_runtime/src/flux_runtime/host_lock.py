# host_lock.py — elect one holder among the workstations, through one JSON file on the share.
#
# Used by the shared active flows (CONFIG/extensions/runs/host.lock) and by a project's Discord bot
# (so another PC takes over when one leaves). The file is JSON, never SQLite on the share (a database
# file there corrupts under concurrent writers):
#   {host, user, pid, nonce, expires, beat}
# nonce = uuid of this backend process, beat = counter bumped at each renewal.
#
# One election step (HostLock.tick, every BEAT_S):
#   * my nonce in the file: renew {expires: now + TTL_S, beat + 1} and read back; another nonce
#     read back means lost;
#   * free (absent, empty, unreadable, released with expires 0) or stale (expired AND beat unchanged
#     for TTL_S of MY monotonic clock, so two clocks never have to agree): write my record, wait 1 to
#     3 s at random, read back, confirm 2 s later;
#   * a valid lock of another backend: follow.
# Two failed reads in a row while holder (share unreachable) = lost. A clean stop writes expires 0;
# Electron may kill the backend without it, so the TTL is the real safety net. Residual window of
# double hold: one beat.

from __future__ import annotations

import asyncio
import json
import os
import random
import socket
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any, cast

BEAT_S = 20.0
TTL_S = 60.0
SETTLE_S = (1.0, 3.0)
CONFIRM_S = 2.0
MAX_READ_FAILURES = 2
WRITE_ATTEMPTS = 3
WRITE_RETRY_S = 0.05

# The lock file is JSON written by other backends: its fields are checked where they are read.
LockRecord = dict[str, Any]
Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]


class HostLock:
    """The lock as one backend sees it. Clocks and sleep are injected so tests control time."""

    def __init__(
        self,
        path: Path,
        *,
        user: str | None = None,
        host: str | None = None,
        nonce: str | None = None,
        clock: Clock = time.time,
        mono: Clock = time.monotonic,
        sleep: Sleep | None = None,
        settle: tuple[float, float] = SETTLE_S,
        confirm_s: float = CONFIRM_S,
    ) -> None:
        self.path = Path(path)
        self.host = host or socket.gethostname()
        self.user = user
        self.pid = os.getpid()
        self.nonce = nonce or uuid.uuid4().hex
        self.clock = clock
        self.mono = mono
        self.sleep: Sleep = sleep or asyncio.sleep
        self.settle = settle
        self.confirm_s = confirm_s

        self.holder = False
        self.last: LockRecord | None = None  # last record read
        self.since: float | None = None  # clock() when this backend became holder

        self._other_beat: tuple[object, object] | None = None  # (nonce, beat) last seen of another backend
        self._other_beat_seen_at = 0.0  # mono() when it last changed
        self._read_failures = 0

    async def tick(self) -> bool:
        """Run one election step. True when this backend became or stopped being the holder."""
        was_holder = self.holder
        try:
            record = await asyncio.to_thread(self.read)
        except OSError:
            self._read_failures += 1
            if self.holder and self._read_failures >= MAX_READ_FAILURES:
                self._lose()
            return was_holder != self.holder

        self._read_failures = 0
        self.last = record

        if record is not None and record.get("nonce") == self.nonce:
            await self._renew(record)
        elif self.holder:
            # Another backend wrote over my record.
            self._lose()
        elif record is None or self._is_stale(record):
            await self._try_to_take()
        return was_holder != self.holder

    def release(self) -> None:
        """Clean stop: write expires 0 so another backend takes over at its next beat."""
        if not self.holder:
            return
        try:
            record = self.read()
            if record is not None and record.get("nonce") == self.nonce:
                self._write({**record, "expires": 0})
        except OSError:
            pass  # the TTL frees the lock anyway
        self._lose()

    def info(self) -> dict[str, Any]:
        """Who holds the lock, for GET /flows/host and the bot status."""
        record = self.last or {}
        holder = None
        if record.get("nonce") and record.get("expires"):
            holder = {key: record.get(key) for key in ("host", "user", "pid", "expires")}
        return {"holder": holder, "me": self.host, "is_holder": self.holder, "since": self.since}

    def read(self) -> LockRecord | None:
        """The record, or None when the lock is free (absent, empty, unreadable).

        Raises OSError when the folder itself cannot be reached (the share is gone).
        """
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            # mkdir raises when the share root is gone: that is a failed read, not a free lock.
            self.path.parent.mkdir(parents=True, exist_ok=True)
            return None
        try:
            record = json.loads(text)
        except ValueError:
            return None
        if not isinstance(record, dict):
            return None
        lock_record = cast("LockRecord", record)
        return lock_record if lock_record.get("nonce") else None

    # ── Election steps ──────────────────────────────────────────────────────────

    async def _renew(self, record: LockRecord) -> None:
        try:
            await asyncio.to_thread(self._write, self._my_record(_beat_of(record) + 1))
            back = await asyncio.to_thread(self.read)
        except OSError:
            return
        self.last = back
        if back is None or back.get("nonce") != self.nonce:
            self._lose()
        elif not self.holder:
            self._win()

    async def _try_to_take(self) -> None:
        try:
            await asyncio.to_thread(self._write, self._my_record(0))
            await self.sleep(random.uniform(*self.settle))
            back = await asyncio.to_thread(self.read)
            if back is None or back.get("nonce") != self.nonce:
                self.last = back
                return
            # Still mine after the random wait: confirm once more before holding.
            await self.sleep(self.confirm_s)
            back = await asyncio.to_thread(self.read)
        except OSError:
            return
        self.last = back
        if back is not None and back.get("nonce") == self.nonce:
            self._win()

    def _is_stale(self, record: LockRecord) -> bool:
        """True when another backend's record may be taken over."""
        if not record.get("expires"):
            return True  # released by a clean stop

        beat = (record.get("nonce"), record.get("beat"))
        now = self.mono()
        if beat != self._other_beat:
            self._other_beat = beat
            self._other_beat_seen_at = now
            return False

        expired = _expires_of(record) < self.clock()
        return expired and now - self._other_beat_seen_at >= TTL_S

    def _win(self) -> None:
        self.holder = True
        self.since = self.clock()

    def _lose(self) -> None:
        self.holder = False
        self.since = None

    # ── File ────────────────────────────────────────────────────────────────────

    def _my_record(self, beat: int) -> LockRecord:
        return {
            "host": self.host,
            "user": self.user,
            "pid": self.pid,
            "nonce": self.nonce,
            "expires": self.clock() + TTL_S,
            "beat": beat,
        }

    def _write(self, record: LockRecord) -> None:
        """Write the record atomically, retried: Windows may refuse os.replace while another host reads."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(WRITE_ATTEMPTS):
            handle, temp_name = tempfile.mkstemp(dir=self.path.parent, prefix=".host_", suffix=".tmp")
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as stream:
                    json.dump(record, stream)
                os.replace(temp_name, self.path)
                return
            except OSError:
                _remove_quietly(temp_name)
                if attempt == WRITE_ATTEMPTS - 1:
                    raise
                time.sleep(WRITE_RETRY_S)


def _beat_of(record: LockRecord) -> int:
    try:
        return int(record.get("beat") or 0)
    except (TypeError, ValueError):
        return 0


def _expires_of(record: LockRecord) -> float:
    try:
        return float(record.get("expires") or 0)
    except (TypeError, ValueError):
        return 0.0


def _remove_quietly(path: str) -> None:
    with suppress(OSError):
        os.unlink(path)
