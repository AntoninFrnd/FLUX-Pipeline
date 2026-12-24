"""The record of a run: the state of its nodes, its log, what is pushed to the screens and written on disk."""

from __future__ import annotations

import asyncio
import copy
import logging
import threading
import time
from pathlib import Path
from typing import Any

from flux_flows.core.model import Flow
from flux_flows.infrastructure import events, runs

log = logging.getLogger("flux.flows.engine")

PUSH_TICK_S = 0.1  # node_state / link_value grouped: 10 pushes per second per run at most
WRITE_EVERY_S = 1.0  # record rewritten once per second at most
DRY_LIMITS_FR = (
    "Essai a blanc : apres un effet simule, les lectures voient le disque reel ; l'essai estime, il ne garantit pas."
)


class RunRecord:
    """What a run shows while it goes and keeps once done."""

    def __init__(
        self, flow: Flow, *, user: str | None, mode: str, folder: Path | None, run_id: str, record: dict[str, Any]
    ) -> None:
        self.flow = flow
        self.flow_name = flow.name
        self.user, self.mode, self.folder = user, mode, folder
        self.run_id = run_id
        self.record = record
        self.record["nodes"] = {nid: {"state": "idle"} for nid in flow.nodes}
        if mode == "dry":
            self.record["report"].append({"node": None, "kind": "limits", "text_fr": DRY_LIMITS_FR})

        self._lock = threading.Lock()
        self._pending: dict[tuple[str, str], dict[str, Any]] = {}
        self._dirty = True

    # -- record and push --------------------------------------------------------
    def _msg(self, kind: str, **fields: object) -> dict[str, Any]:
        return {"type": kind, "run_id": self.run_id, "flow": self.flow_name, **fields}

    def _node(self, nid: str) -> dict[str, Any]:
        return self.record["nodes"].setdefault(nid, {"state": "idle"})

    def _set_state(self, nid: str, state: str, error: str | None = None, values: dict[str, Any] | None = None) -> None:
        with self._lock:
            entry = self._node(nid)
            now = runs.now_iso()
            entry["state"] = state
            if state == "running":
                entry["started"] = now
                entry.pop("ended", None)
                entry["count"] = entry.get("count", 0) + 1
            else:
                entry["ended"] = now
            if error is not None:
                entry["error"] = error
            if values is not None:
                entry["values"] = {k: runs.preview(v) for k, v in values.items()}
            msg = self._msg(
                "node_state",
                node=nid,
                state=state,
                started=entry.get("started"),
                ended=entry.get("ended"),
                count=entry.get("count", 0),
            )
            if error is not None:
                msg["error"] = error
            self._pending[("node", nid)] = msg
            self._dirty = True

    def _link_value(self, key: str, value: object) -> None:
        with self._lock:
            entry = self.record["links"].setdefault(key, {"count": 0})
            entry["value"] = runs.clip_value(value)
            entry["count"] += 1
            self._pending[("link", key)] = self._msg(
                "link_value", link=key, preview=runs.preview(value), count=entry["count"]
            )
            self._dirty = True

    def node_log(self, nid: str, level: str, text: str) -> None:
        """A line of the node's log, kept in the record and pushed at once."""
        line = {"at": runs.now_iso(), "level": level, "text": str(text)}
        with self._lock:
            runs.add_log(self._node(nid), line)
            self._dirty = True
        events.emit(self._msg("log", node=nid, level=level, text=str(text)))

    def notify(self, nid: str, level: str, text: str, path: str | None) -> None:
        """A message for the artist's screen, logged on the node too."""
        self.node_log(nid, level, f"notification : {text}")
        events.emit(self._msg("notify", node=nid, level=level, text=text, path=path, user=self.user))

    def _flush_pushes(self) -> None:
        with self._lock:
            pending, self._pending = list(self._pending.values()), {}
        for msg in pending:
            events.emit(msg)

    def _snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._dirty = False
            return copy.deepcopy(self.record)

    async def _write(self) -> None:
        if self.folder is None:
            self._dirty = False
            return
        snap = self._snapshot()
        try:
            await asyncio.to_thread(runs.write_record, self.folder, snap)
        except OSError as exc:
            log.warning("run %s: record not written: %s", self.run_id, exc)

    async def _ticker(self) -> None:
        last_write = time.monotonic()
        while True:
            await asyncio.sleep(PUSH_TICK_S)
            self._flush_pushes()
            if self._dirty and time.monotonic() - last_write >= WRITE_EVERY_S:
                last_write = time.monotonic()
                await self._write()

    def record_copy(self) -> dict[str, Any]:
        """The record as it is now, safe to read while node threads write it."""
        with self._lock:
            return copy.deepcopy(self.record)

    def _finished_msg(self) -> dict[str, Any]:
        return self._msg(
            "run_finished",
            status=self.record["status"],
            duration_ms=self.record["duration_ms"],
            error=self.record["error"],
            mode=self.mode,
        )
