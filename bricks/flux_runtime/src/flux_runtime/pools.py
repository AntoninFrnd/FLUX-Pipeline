# pools.py — the bounded thread pools for heavy work, apart from asyncio's default executor.
#
# Production scans and publishes once shared the default executor with the light polling reads
# (activity, chat): under load the polls queued behind them (chat p95 760 ms, 2026-10-22). Heavy
# jobs run in HEAVY; Flows node bodies, which may block up to 600 s on a DCC, run in FLOWS so they
# never starve the publishes. No thread starts before the first job.

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

HEAVY_WORKERS = 16
FLOWS_WORKERS = 8

HEAVY = ThreadPoolExecutor(max_workers=HEAVY_WORKERS, thread_name_prefix="flux-heavy")
FLOWS = ThreadPoolExecutor(max_workers=FLOWS_WORKERS, thread_name_prefix="flux-flows")
