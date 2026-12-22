# events.py - in-process event bus: a feature announces what happened, listeners react.
#
# The emitter never knows who listens (activity emits, notify and Flows listen), so no
# feature imports its consumers. Who listens is declared once, in WIRING_MODULE
# (backend/event_wiring.py), loaded at the first emit of the process: a publish made
# inside Maya or Nuke reaches the same listeners as one made in the backend.
#
# Listeners are called in the emitter's thread and must return at once (notify hands its
# work to a daemon thread, Flows to its event loop). A listener never fails the emitter.
# Stdlib only: importable from a DCC's Python.

from __future__ import annotations

import importlib
import threading
from collections.abc import Callable
from typing import Any

from flux_runtime.logs import get_logger

log = get_logger(__name__)

# Event kinds and their payload keys.
PUBLISH_DONE = "publish_done"  # user, filename, project, dest_folder, soft
MENTIONS = "mentions"  # from_user, targets, project, kind, detail, entity, text

WIRING_MODULE = "event_wiring"

Listener = Callable[[dict[str, Any]], Any]

_listeners: dict[str, list[Listener]] = {}
_lock = threading.Lock()
_wired = False


def listen(kind: str, listener: Listener) -> None:
    """Call *listener(payload)* on each *kind* event (once, even if listened twice)."""
    with _lock:
        callbacks = _listeners.setdefault(kind, [])
        if listener not in callbacks:
            callbacks.append(listener)


def unlisten(kind: str, listener: Listener) -> None:
    """Stop calling *listener* on *kind* events, nothing to do if it was not listening."""
    with _lock:
        callbacks = _listeners.get(kind, [])
        if listener in callbacks:
            callbacks.remove(listener)


def ensure_wired() -> None:
    """Load the default listeners of this process (WIRING_MODULE.wire()), once."""
    global _wired
    with _lock:
        if _wired:
            return
        _wired = True
    try:
        importlib.import_module(WIRING_MODULE).wire()
    except Exception as exc:  # noqa: BLE001 - no listener is better than a failed emitter
        log.warning("event listeners not wired: %s", exc)


def emit(kind: str, payload: dict[str, Any]) -> None:
    """Hand *payload* to every listener of *kind*. Never raises."""
    ensure_wired()
    with _lock:
        callbacks = list(_listeners.get(kind, ()))
    for listener in callbacks:
        try:
            listener(payload)
        except Exception as exc:  # noqa: BLE001 - a listener never fails the emitter
            log.warning("%s listener %s failed: %s", kind, getattr(listener, "__name__", listener), exc)
