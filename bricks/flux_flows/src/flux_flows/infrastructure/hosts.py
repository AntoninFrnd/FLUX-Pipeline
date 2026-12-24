"""Which workstation runs the shared active flows (01_ARCHITECTURE §9, 00_LOGIQUE n°2).

The election itself is core/host_lock.py (shared with the Discord bot, ADR 0082); this module
names the lock of the Flows: config/extensions/runs/host.lock.
"""

from __future__ import annotations

from pathlib import Path

from flux_runtime.host_lock import BEAT_S, CONFIRM_S, MAX_READ_FAILURES, SETTLE_S, TTL_S, HostLock

# The timings and the lock are re-exported for the scheduler and the tests.
__all__ = ["BEAT_S", "CONFIRM_S", "LOCK_NAME", "MAX_READ_FAILURES", "SETTLE_S", "TTL_S", "HostLock", "lock_path"]

LOCK_NAME = "host.lock"


def lock_path() -> Path | None:
    """config/extensions/runs/host.lock, None without FLUX_ROOT."""
    # Read at the call: the tests patch the locations module.
    from flux_flows.infrastructure import locations  # noqa: PLC0415

    try:
        return locations.extensions_dir() / "runs" / LOCK_NAME
    except RuntimeError:
        return None
