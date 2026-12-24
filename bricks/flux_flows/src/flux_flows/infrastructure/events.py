"""The internal message bus of the Flows (01_ARCHITECTURE §1, §10).

A leaf module: stdlib only, importable from anywhere (backend/event_wiring.py
hands it the core.events PUBLISH_DONE of a publish, P5). The engine emits run messages (run_started,
node_state, link_value, log, run_finished, notify); each WS client of
/flows/ws holds one Subscription.

Thread safe: emit() may be called from a worker thread; the message is handed
to the subscriber's event loop with call_soon_threadsafe. No subscriber = no-op.
A subscription keeps at most MAX_QUEUE messages: link_value and log are dropped
first, then the oldest message, never run_finished.

P5: local listeners (``listen`` / ``signal``) carry the events born in a backend
(publish_done for event.on_publish) to the scheduler, never to the WS. publish_done
is the only entry point event_wiring uses: it is cut by FLUX_FLOWS_HOOKS=0 (read at each
call, like flux_actions/switch.py), a no-op without listener, and never raises.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from collections import deque
from collections.abc import Callable
from typing import Any

MAX_QUEUE = 500
DROP_FIRST = ("link_value", "log")
NEVER_DROP = ("run_finished",)


class Subscription:
    """Messages for one listener, filtered by run_id / flow (None = everything)."""

    def __init__(self, loop: asyncio.AbstractEventLoop, max_queue: int = MAX_QUEUE) -> None:
        self.loop = loop
        self.max_queue = max_queue
        self.run_id: str | None = None
        self.flow: str | None = None
        self.dropped = 0
        self._queue: deque[dict[str, Any]] = deque()
        self._ready = asyncio.Event()
        self._closed = False

    def set_filter(self, run_id: str | None = None, flow: str | None = None) -> None:
        """Keep only the messages of one run or one flow, None or "" = everything."""
        self.run_id, self.flow = run_id or None, flow or None

    def wants(self, message: dict[str, Any]) -> bool:
        """True when *message* passes the filters; a message without run_id / flow always does."""
        if self.run_id and message.get("run_id") not in (None, self.run_id):
            return False
        return not (self.flow and message.get("flow") not in (None, self.flow))

    def _drop_one(self) -> bool:
        for kinds in (DROP_FIRST, None):
            for i, msg in enumerate(self._queue):
                kind = msg.get("type")
                if (kinds is None and kind not in NEVER_DROP) or (kinds is not None and kind in kinds):
                    del self._queue[i]
                    self.dropped += 1
                    return True
        return False

    def push(self, message: dict[str, Any]) -> None:
        """Called on the subscriber's loop."""
        if self._closed or not self.wants(message):
            return
        while len(self._queue) >= self.max_queue:
            if not self._drop_one():
                break
        self._queue.append(message)
        self._ready.set()

    async def get(self) -> dict[str, Any]:
        """Next message, waiting for one."""
        while not self._queue:
            self._ready.clear()
            await self._ready.wait()
        return self._queue.popleft()

    def pending(self) -> list[dict[str, Any]]:
        """The messages not read yet, left in the queue."""
        return list(self._queue)

    def close(self) -> None:
        """Ignore every later message."""
        self._closed = True


_SUBS: list[Subscription] = []
_LOCK = threading.Lock()


def subscribe(loop: asyncio.AbstractEventLoop | None = None, max_queue: int = MAX_QUEUE) -> Subscription:
    """A new subscription delivered on *loop*, the running one by default."""
    sub = Subscription(loop or asyncio.get_running_loop(), max_queue)
    with _LOCK:
        _SUBS.append(sub)
    return sub


def unsubscribe(sub: Subscription) -> None:
    """Close *sub* and stop sending it messages."""
    sub.close()
    with _LOCK:
        if sub in _SUBS:
            _SUBS.remove(sub)


def emit(message: dict[str, Any]) -> None:
    """Hand *message* to every subscriber, from any thread. Never raises."""
    with _LOCK:
        subs = list(_SUBS)
    if not subs:
        return
    try:
        current = asyncio.get_running_loop()
    except RuntimeError:
        current = None
    for sub in subs:
        try:
            if sub.loop is current:
                sub.push(message)
            elif not sub.loop.is_closed():
                sub.loop.call_soon_threadsafe(sub.push, message)
        except RuntimeError:  # loop closed between the check and the call
            continue


# -- local listeners (P5) ---------------------------------------------------------------

HOOKS_ENV = "FLUX_FLOWS_HOOKS"
_FALSE = {"0", "false", "no", "off"}
# A listener is (its loop, its callback), also the handle that removes it.
Listener = tuple[asyncio.AbstractEventLoop, Callable[[dict[str, Any]], object]]
_LISTENERS: dict[str, list[Listener]] = {}
_log = logging.getLogger("flux.flows.events")


def hooks_enabled() -> bool:
    """False when FLUX_FLOWS_HOOKS is falsey (rollback switch, read at each call)."""
    return os.environ.get(HOOKS_ENV, "1").strip().lower() not in _FALSE


def listen(
    kind: str, callback: Callable[[dict[str, Any]], object], loop: asyncio.AbstractEventLoop | None = None
) -> Listener:
    """Call ``callback(payload)`` on *loop* for each ``signal(kind, ...)``. Returns a handle."""
    handle = (loop or asyncio.get_running_loop(), callback)
    with _LOCK:
        _LISTENERS.setdefault(kind, []).append(handle)
    return handle


def unlisten(kind: str, handle: Listener) -> None:
    """Remove a listener added by ``listen``."""
    with _LOCK:
        if handle in _LISTENERS.get(kind, []):
            _LISTENERS[kind].remove(handle)


def has_listeners(kind: str) -> bool:
    """True when someone listens to *kind*."""
    with _LOCK:
        return bool(_LISTENERS.get(kind))


def signal(kind: str, payload: dict[str, Any]) -> None:
    """Hand *payload* to the listeners of *kind*, from any thread. Never raises."""
    with _LOCK:
        handles = list(_LISTENERS.get(kind, []))
    for loop, callback in handles:
        try:
            if not loop.is_closed():
                loop.call_soon_threadsafe(callback, payload)
        except RuntimeError:
            continue


def publish_done(
    user: object, filename: object, project: object, dest_folder: object = None, soft: object = ""
) -> None:
    """A publish succeeded (features.activity.api.log_publish). Non blocking:
    switch off or no listener = nothing at all; any problem is logged, never raised."""
    try:
        if not hooks_enabled() or not has_listeners("publish_done"):
            return
        signal(
            "publish_done",
            {
                "user": str(user or ""),
                "filename": str(filename or ""),
                "project": str(project or ""),
                "dest_folder": str(dest_folder) if dest_folder else "",
                "soft": str(soft or "").strip().lower(),
            },
        )
    except Exception:  # noqa: BLE001 - a publish never fails because of a flow hook
        _log.warning("publish_done hook skipped", exc_info=True)
