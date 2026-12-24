"""The background task of the Flows: active flows and their events
(01_ARCHITECTURE §9; 00_LOGIQUE §4, n°2, n°22).

start() in the lifespan of backend/main.py (in a try/except), stop() after its yield.
FLUX_FLOWS_SCHEDULER=0 turns it off (read at start). Idle while FLUX_ROOT or the user
is missing (first launch): checked again at each beat. No service: no FLUX open = no run.

Main loop, one beat every BEAT_S (20 s):
  * host lock election (hosts.py);
  * active flows read again every REFRESH_S (60 s) and at each (de)activation
    (request_refresh): team config/extensions/flows, every DOSSIER_PROJETS/*/_flux_setup/flows,
    the perso flows of the local user. Each runs its ``active_version``;
  * watchers (re)armed: global events (schedule, new_file, when) only on the lock
    holder for team / project flows, always for perso flows; scene_opened is local
    (one poller per soft); at most MAX_WATCHERS. on_publish listens to events.publish_done.
Lock lost: global watchers disarmed, the global runs they started end ``interrupted``.

schedule: the slot is noted in state.json (last_schedule {node: {slot, ran_at}}) BEFORE
the run under the flow lock: a backend that sees it noted does not fire (idempotent).
Only the last elapsed slot counts: missed slots fire once (catch_up_once) or are noted
without firing (skip). Activation notes the last elapsed slot (no catch up before it).
new_file: first scan = baseline (seen files kept in runs/<flow>/seen_<node>.json), one
run per new file, size stable on 2 scans (wait_stable). when: the pure subgraph of
``condition`` is evaluated each tick; fires on false -> true, first value = baseline.
page_data (P7, ADR 0066 n°6): the journals of a page collection (every author, every machine)
read when their etag moves; first read = baseline (runs/<flow>/seen_<node>.json), then one run
per record added (or changed, `on`), MAX_PAGE_FIRES per read. A team flow on a collection
`per: project` watches that collection in every project; a folder seen for the first time
after the baseline is new data (the folder appears with its first record), so it fires.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast

from dcc import api as dcc_api
from flux_runtime.files import read_shared_text, replace_text

from flux_flows.infrastructure import events, hosts, runs
from flux_flows.services.engine import Run
from flux_flows.core.model import Flow
from flux_flows.core.ports import plugged_ports

log = logging.getLogger("flux.flows.scheduler")

SWITCH_ENV = "FLUX_FLOWS_SCHEDULER"
REFRESH_S = 60.0
MAX_WATCHERS = 50
SCHEDULE_TICK_S = 15.0
ON_TIME_S = 120.0  # a slot fired within 2 min of its time is not a catch up
MIN_EVERY_S = 5.0
MIN_SCENE_EVERY_S = 2.0
GLOBAL_EVENTS = ("event.schedule", "event.new_file", "event.when", "event.page_data")
MAX_PAGE_FIRES = 20  # runs started by one page_data read (a big sync never floods the engine)
SCENE_OPENED = "event.scene_opened"
SCENE_SOFTS = {"maya": "Maya", "houdini": "Houdini", "nuke": "Nuke"}
_FALSE = {"0", "false", "no", "off"}
DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def enabled() -> bool:
    """False when FLUX_FLOWS_SCHEDULER is falsey."""
    return os.environ.get(SWITCH_ENV, "1").strip().lower() not in _FALSE


# -- schedule slots -------------------------------------------------------------------


def parse_days(value: object) -> set[int]:
    """'daily' / empty = every day; else names separated by commas or spaces."""
    text = str(value or "daily").strip().lower()
    if text in ("daily", "*", "all"):
        return set(range(7))
    out: set[int] = set()
    for part in text.replace(",", " ").split():
        if part not in DAY_NAMES:
            raise ValueError(part)
        out.add(DAY_NAMES.index(part))
    if not out:
        raise ValueError(text)
    return out


def parse_time(value: object) -> tuple[int, int]:
    """(hour, minute) of "HH:MM"; ValueError for anything else."""
    text = str(value or "").strip()
    hh, sep, mm = text.partition(":")
    if not sep or not hh.isdigit() or not mm.isdigit() or len(mm) != 2:
        raise ValueError(text)
    h, m = int(hh), int(mm)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(text)
    return h, m


def schedule_param_error(name: str, value: object) -> tuple[str, str] | None:
    """(fr, en) message when a Schedule param is invalid (validate.py), else None."""
    try:
        if name == "days":
            parse_days(value)
        elif name == "time":
            parse_time(value if value is not None else "08:00")
        elif name == "missed" and value not in (None, "", "catch_up_once", "skip"):
            return ("Creneau manque : catch_up_once ou skip", "Missed slot: catch_up_once or skip")
    except ValueError:
        if name == "days":
            return ("Jours : daily, ou mon,tue,wed,thu,fri,sat,sun", "Days: daily, or mon,tue,wed,thu,fri,sat,sun")
        return ("Heure attendue au format HH:MM (08:30)", "Time expected as HH:MM (08:30)")
    return None


def last_slot(now: datetime, days: object, time_text: object) -> datetime | None:
    """Most recent slot <= *now* (None when the params are invalid)."""
    try:
        wanted, (h, m) = parse_days(days), parse_time(time_text or "08:00")
    except ValueError:
        return None
    for back in range(8):
        day = (now - timedelta(days=back)).replace(hour=h, minute=m, second=0, microsecond=0)
        if day <= now and day.weekday() in wanted:
            return day
    return None


def next_slot(now: datetime, days: object, time_text: object) -> datetime | None:
    """First slot after *now* (None when the params are invalid)."""
    try:
        wanted, (h, m) = parse_days(days), parse_time(time_text or "08:00")
    except ValueError:
        return None
    for ahead in range(8):
        day = (now + timedelta(days=ahead)).replace(hour=h, minute=m, second=0, microsecond=0)
        if day > now and day.weekday() in wanted:
            return day
    return None


def note_slot(root: Path, name: str, node: str, slot: datetime, *, ran: bool) -> bool:
    """Note *slot* for the Schedule *node* in state.json, unless this slot (or a later
    one) is already noted. True when this call noted it (= this backend fires)."""
    # Read at the call, like the other flows modules below: tests patch them.
    from flux_flows.infrastructure import store  # noqa: PLC0415

    iso = slot.isoformat(timespec="seconds")

    def change(state: dict[str, Any]) -> bool:
        noted: dict[str, dict[str, Any]] = dict(state.get("last_schedule") or {})
        if str((noted.get(node) or {}).get("slot") or "") >= iso:
            return False
        noted[node] = {"slot": iso, "ran_at": datetime.now().isoformat(timespec="seconds") if ran else None}
        state["last_schedule"] = noted
        return True

    return store.update_state(root, name, change) is not None


def note_activation(root: Path, name: str, flow: Flow, now: datetime | None = None) -> None:
    """At activation: the last elapsed slot of each Schedule is noted (no catch up before)."""
    now = now or datetime.now()
    for nid, node in flow.nodes.items():
        if node.type == "event.schedule":
            slot = last_slot(now, node.params.get("days"), node.params.get("time"))
            if slot is not None:
                note_slot(root, name, nid, slot, ran=False)


# -- active flows ----------------------------------------------------------------------


@dataclass
class ActiveFlow:
    """A flow this backend runs, in its active version."""

    scope: str
    project: str | None
    name: str
    version: int
    flow: Flow
    root: Path

    @property
    def key(self) -> str:
        """Name of the flow across scopes and projects."""
        return f"{self.scope}|{self.project or ''}|{self.name}"


def scan_active(user: str | None) -> list[ActiveFlow]:
    """Every active flow this backend may run (sync: call it in a thread)."""
    from flux_flows.infrastructure import locations, store  # noqa: PLC0415

    folders: list[tuple[str, str | None, Path]] = []
    try:
        folders.append(("team", None, locations.scope_dir("team")))
        if user:
            folders.append(("perso", None, locations.scope_dir("perso", user=user)))
        projects = plugged_ports().folders.projects_dir()
        if projects.is_dir():
            for entry in sorted(projects.iterdir()):
                flows_dir = locations.project_flows_dir(entry.name)
                if entry.is_dir() and flows_dir.is_dir():
                    folders.append(("project", entry.name, flows_dir))
    except (RuntimeError, OSError) as exc:
        log.warning("active flows: %s", exc)
    found: list[ActiveFlow] = []
    for scope, project, root in folders:
        if not root.is_dir():
            continue
        for name, version in store.active_names(root):
            try:
                got = store.read_flow({scope: root}, scope, name, version)
            except Exception as exc:  # noqa: BLE001 - a broken flow never stops the others
                log.warning("active flow %s/%s v%s unreadable: %s", scope, name, version, exc)
                continue
            found.append(ActiveFlow(scope, project, name, version, got["flow"], root))
    return found


# -- watchers ----------------------------------------------------------------------------


@dataclass
class Watcher:
    """One event node being watched."""

    key: str  # <flow key>|<node id>
    kind: str  # event type
    af: ActiveFlow
    node: str
    signature: str
    task: asyncio.Task[None] | None = None
    state: dict[str, Any] = field(default_factory=dict[str, Any])

    def info(self) -> dict[str, Any]:
        """Line of GET /flows/host about this watcher."""
        shown: dict[str, Any] = {}
        for key, value in self.state.items():
            if key in ("next", "last_fire", "error", "folder"):
                shown[key] = value
        return {
            "flow": self.af.name,
            "scope": self.af.scope,
            "project": self.af.project,
            "version": self.af.version,
            "node": self.node,
            "kind": self.kind,
            **shown,
        }


def _every(params: dict[str, Any], default: float, minimum: float) -> float:
    try:
        value = float(params.get("every_s") or default)
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


def _read_seen(path: Path) -> Any:  # noqa: ANN401 - whatever the JSON file holds
    """What a watcher saw before FLUX closed, None the first time. A refused file raises (the next tick tries again):
    taken for a first time, every file arrived meanwhile would be ignored."""
    try:
        return json.loads(read_shared_text(path))
    except (FileNotFoundError, ValueError):
        return None


def scan_folder(folder: Path, pattern: str, recursive: bool) -> dict[str, int]:
    """{relative path: size} of the files of *folder* matching *pattern* (os.scandir)."""
    from flux_flows.core.patterns import mask  # noqa: PLC0415

    out: dict[str, int] = {}
    stack = [folder]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if recursive and not entry.name.startswith("."):
                        stack.append(Path(entry.path))
                elif entry.is_file():
                    out[str(Path(entry.path).relative_to(folder))] = entry.stat().st_size
            except OSError:
                continue
    names = list(out)
    basenames = [Path(n).name for n in names]
    keep = mask(pattern or "*", basenames)
    return {n: out[n] for n, k in zip(names, keep, strict=True) if k}


# -- the scheduler -------------------------------------------------------------------------


class Scheduler:
    """One per backend. Everything injectable for the tests."""

    def __init__(
        self,
        *,
        user_fn: Callable[[], str | None] | None = None,
        lock: hosts.HostLock | None = None,
        scan_fn: Callable[..., list[ActiveFlow]] | None = None,
        now_fn: Callable[[], datetime] = datetime.now,
        beat_s: float = hosts.BEAT_S,
        refresh_s: float = REFRESH_S,
        instances_fn: Callable[[str], list[dict[str, Any]]] | None = None,
        context_fn: Callable[[str, int], dict[str, Any]] | None = None,
        max_watchers: int = MAX_WATCHERS,
    ) -> None:
        self.user_fn = user_fn or _current_user
        self.lock = lock
        self.scan_fn = scan_fn or scan_active
        self.now_fn = now_fn
        self.beat_s, self.refresh_s = beat_s, refresh_s
        self.instances_fn = instances_fn or dcc_api.scan_instances
        self.context_fn = context_fn or dcc_api.instance_context
        self.max_watchers = max_watchers
        self.user: str | None = None
        self.flows: list[ActiveFlow] = []
        self.watchers: dict[str, Watcher] = {}
        self.skipped: list[str] = []  # watchers over the cap
        self.scene_pollers: dict[str, asyncio.Task[None]] = {}
        self.scene_state: dict[str, dict[int, str]] = {}  # soft -> {port: open scene}
        self.started_runs: dict[str, Run] = {}  # run_id -> run started by a global event
        self.running = False
        self.reason: str | None = None  # why idle
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._refresh_due = 0.0
        self._listener: events.Listener | None = None

    # -- lifecycle -------------------------------------------------------------------
    def start(self) -> None:
        """Run the main loop on the running event loop."""
        if self._task is None:
            self.running = True
            self._task = asyncio.get_running_loop().create_task(self._main())

    async def stop(self) -> None:
        """Stop the loop and the watchers, interrupt their runs and release the host lock."""
        self.running = False
        if self._task is not None:
            self._task.cancel()
            # Cancelled, or the loop's last error.
            with contextlib.suppress(BaseException):
                await self._task
            self._task = None
        await self._disarm_all("arret du backend")
        if self._listener is not None:
            events.unlisten("publish_done", self._listener)
            self._listener = None
        if self.lock is not None:
            await asyncio.to_thread(self.lock.release)

    def request_refresh(self) -> None:
        """Read the active flows again now (activation, deactivation)."""
        self._refresh_due = 0.0
        self._wake.set()

    # -- main loop -----------------------------------------------------------------------
    def _ready(self) -> bool:
        from flux_flows.infrastructure import locations  # noqa: PLC0415

        self.user = self.user_fn()
        if not self.user:
            self.reason = "pas d'utilisateur"
            return False
        try:
            locations.extensions_dir()
        except RuntimeError:
            self.reason = "FLUX_ROOT inconnu"
            return False
        self.reason = None
        return True

    async def _main(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            try:
                await self.beat(loop.time())
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("scheduler beat failed")
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self.beat_s)

    async def beat(self, now_m: float) -> None:
        """One step: election, then the active flows and the watchers if due."""
        if not self._ready():
            return
        if self.lock is None:
            path = hosts.lock_path()
            if path is None:
                return
            self.lock = hosts.HostLock(path, user=self.user)
        if self._listener is None:
            self._listener = events.listen("publish_done", self._on_publish)
        changed = await self.lock.tick()
        if changed:
            events.emit({"type": "host", **self.lock.info()})
            if not self.lock.holder:
                await self._interrupt_global("verrou perdu : un autre poste execute les flows actifs")
        if changed or now_m >= self._refresh_due:
            self._refresh_due = now_m + self.refresh_s
            await self.refresh()

    @property
    def holder(self) -> bool:
        """True when this backend is the one that runs the shared flows."""
        return bool(self.lock and self.lock.holder)

    async def refresh(self) -> None:
        """Read the active flows and re-arm the watchers."""
        try:
            self.flows = await asyncio.to_thread(self.scan_fn, self.user)
        except Exception:
            log.exception("active flows unreadable")
            return
        await self._arm()

    # -- watchers --------------------------------------------------------------------------
    def _wanted(self) -> list[Watcher]:
        wanted: list[Watcher] = []
        for af in self.flows:
            for nid, node in af.flow.nodes.items():
                if node.bypass:
                    continue
                if node.type in GLOBAL_EVENTS and (af.scope == "perso" or self.holder):
                    pass
                elif node.type != SCENE_OPENED:
                    continue
                sig = json.dumps([af.version, node.type, node.params], sort_keys=True, default=str)
                wanted.append(Watcher(f"{af.key}|{nid}", node.type, af, nid, sig))
        return wanted

    async def _arm(self) -> None:
        wanted = self._wanted()
        self.skipped = [w.key for w in wanted[self.max_watchers :]]
        if self.skipped:
            log.warning("flows: %d surveillants au dela du plafond de %d ignores", len(self.skipped), self.max_watchers)
        keep = {w.key: w for w in wanted[: self.max_watchers]}
        for key, old in list(self.watchers.items()):
            if key not in keep or keep[key].signature != old.signature:
                self._cancel(self.watchers.pop(key))
        for key, w in keep.items():
            if key in self.watchers:
                self.watchers[key].af = w.af  # same version and params: keep its state
                continue
            self.watchers[key] = w
            if w.kind != SCENE_OPENED:
                w.task = asyncio.get_running_loop().create_task(self._watch(w))
        self._arm_scene_pollers()

    def _cancel(self, w: Watcher) -> None:
        if w.task is not None:
            w.task.cancel()

    async def _disarm_all(self, reason: str) -> None:
        for w in list(self.watchers.values()):
            self._cancel(w)
        self.watchers.clear()
        for task in self.scene_pollers.values():
            task.cancel()
        self.scene_pollers.clear()
        await self._interrupt_global(reason)

    async def _interrupt_global(self, reason: str) -> None:
        for run in list(self.started_runs.values()):
            run.interrupt(reason)
        self.started_runs.clear()
        if not self.holder:
            for key, w in list(self.watchers.items()):
                if w.kind in GLOBAL_EVENTS and w.af.scope != "perso":
                    self._cancel(self.watchers.pop(key))

    async def _watch(self, w: Watcher) -> None:
        body = {
            "event.schedule": self._watch_schedule,
            "event.new_file": self._watch_new_file,
            "event.when": self._watch_when,
            "event.page_data": self._watch_page_data,
        }[w.kind]
        try:
            await body(w)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            w.state["error"] = str(exc)
            log.exception("watcher %s stopped", w.key)

    # -- firing ------------------------------------------------------------------------------
    async def fire(self, af: ActiveFlow, nid: str, payload: dict[str, Any], *, track: bool = False) -> dict[str, Any]:
        """Start the active version of *af* from event *nid* with *payload*."""
        from flux_flows.services import engine  # noqa: PLC0415

        folder = runs.runs_dir(af.scope, project=af.project, user=self.user)
        run = engine.Run(
            af.flow,
            scope=af.scope,
            project=af.project,
            user=self.user,
            version=af.version,
            event=nid,
            payload=payload,
            folder=folder,
        )
        record = await engine.manager().submit(run)
        if track and record["status"] in runs.LIVE_STATUSES and af.scope != "perso":
            self.started_runs[run.run_id] = run
            if run.task is not None:
                run_id = run.run_id
                run.task.add_done_callback(lambda _task: self.started_runs.pop(run_id, None))
        return record

    async def _probe(self, af: ActiveFlow, nid: str) -> dict[str, Any]:
        """Inputs of event *nid* evaluated from their pure sources (nothing runs)."""
        from flux_flows.services import engine  # noqa: PLC0415

        probe = engine.Run(
            af.flow,
            scope=af.scope,
            project=af.project,
            user=self.user,
            mode="dry",
            event=nid,
            folder=None,
            checked=False,
        )
        return await probe.evaluate_inputs(nid)

    # -- event.schedule ------------------------------------------------------------------------
    async def schedule_tick(self, w: Watcher) -> dict[str, Any] | None:
        """Fire *w* if its last slot is not noted yet. Returns the run record, if any."""
        params = w.af.flow.nodes[w.node].params
        now = self.now_fn()
        upcoming = next_slot(now, params.get("days"), params.get("time"))
        w.state["next"] = upcoming.isoformat(timespec="seconds") if upcoming else None
        slot = last_slot(now, params.get("days"), params.get("time"))
        if slot is None:
            return None
        missed = (now - slot).total_seconds() > ON_TIME_S
        skip = missed and str(params.get("missed") or "catch_up_once") == "skip"
        noted = await asyncio.to_thread(note_slot, w.af.root, w.af.name, w.node, slot, ran=not skip)
        if not noted or skip:
            return None
        w.state["last_fire"] = slot.isoformat(timespec="seconds")
        return await self.fire(
            w.af, w.node, {"fired_at": slot.isoformat(timespec="seconds"), "missed": missed}, track=True
        )

    async def _watch_schedule(self, w: Watcher) -> None:
        while True:
            try:
                await self.schedule_tick(w)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - logged, the slot is not noted so the next tick tries again
                w.state["error"] = str(exc)
                log.warning("schedule %s: %s", w.key, exc)
            await asyncio.sleep(SCHEDULE_TICK_S)

    # -- event.new_file --------------------------------------------------------------------------
    def _seen_path(self, w: Watcher) -> Path | None:
        folder = runs.runs_dir(w.af.scope, project=w.af.project, user=self.user)
        return folder / w.af.name / f"seen_{w.node}.json" if folder is not None else None

    async def new_file_tick(self, w: Watcher) -> list[dict[str, Any]]:
        """One scan. Returns the records of the runs started."""
        from flux_runtime.pools import HEAVY  # noqa: PLC0415

        inputs = await self._probe(w.af, w.node)
        folder = Path(str(inputs.get("folder") or ""))
        pattern = str(inputs.get("pattern") or "*")
        recursive = bool(inputs.get("recursive"))
        stable = inputs.get("wait_stable", True) is not False
        sig = f"{folder}|{pattern}|{recursive}"
        w.state["folder"] = str(folder)
        if not str(folder) or not folder.is_dir():
            w.state["error"] = f"dossier introuvable : {folder}"
            return []
        w.state.pop("error", None)
        loop = asyncio.get_running_loop()
        files = await loop.run_in_executor(HEAVY, scan_folder, folder, pattern, recursive)
        seen_path = self._seen_path(w)
        if "seen" not in w.state:  # from the file: files arrived while FLUX was closed fire now
            stored: Any = None
            if seen_path is not None:
                stored = await asyncio.to_thread(_read_seen, seen_path)
            saved = cast("dict[str, Any]", stored) if isinstance(stored, dict) else {}
            if saved.get("sig") == sig and isinstance(saved.get("seen"), list):
                w.state["seen"], w.state["pending"] = set(cast("list[str]", saved["seen"])), {}
            else:  # first scan = baseline, nothing fires
                w.state["seen"], w.state["pending"], w.state["sig"] = set(files), {}, sig
                await self._save_seen(seen_path, sig, w.state["seen"])
                return []
        seen: set[str] = w.state["seen"]
        pending = cast("dict[str, int]", w.state["pending"])
        ready: list[str] = []
        for rel, size in sorted(files.items()):
            if rel in seen:
                continue
            if not stable or pending.get(rel) == size:
                ready.append(rel)
                pending.pop(rel, None)
            else:
                pending[rel] = size
        for rel in list(pending):
            if rel not in files:
                pending.pop(rel)
        seen.intersection_update(files)  # a file deleted then dropped again fires again
        seen.update(ready)
        if ready:
            await self._save_seen(seen_path, sig, seen)
        started: list[dict[str, Any]] = []
        for rel in ready:
            path = folder / rel
            started.append(await self.fire(w.af, w.node, {"path": str(path)}, track=True))
            w.state["last_fire"] = str(path)
        return started

    async def _save_seen(self, path: Path | None, sig: str, seen: set[str]) -> None:
        if path is None:
            return
        try:
            await asyncio.to_thread(replace_text, path, json.dumps({"sig": sig, "seen": sorted(seen)}))
        except OSError as exc:
            log.warning("seen files not saved (%s): %s", path, exc)

    async def _watch_new_file(self, w: Watcher) -> None:
        every = _every(w.af.flow.nodes[w.node].params, 30, MIN_EVERY_S)
        while True:
            try:
                await self.new_file_tick(w)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - logged, next tick tries again
                w.state["error"] = str(exc)
                log.warning("new_file %s: %s", w.key, exc)
            await asyncio.sleep(every)

    # -- event.when ---------------------------------------------------------------------------------
    async def when_tick(self, w: Watcher) -> dict[str, Any] | None:
        """One look at the condition of *w*; a run record when it just became true."""
        try:
            value = bool((await self._probe(w.af, w.node)).get("condition"))
        except Exception as exc:  # noqa: BLE001 - an error is logged, never fires
            w.state["error"] = str(exc)
            return None
        w.state.pop("error", None)
        previous = w.state.get("value")
        w.state["value"] = value
        if previous is False and value:
            w.state["last_fire"] = self.now_fn().isoformat(timespec="seconds")
            return await self.fire(w.af, w.node, {}, track=True)
        return None

    # -- event.page_data (P7) -------------------------------------------------------------------
    async def page_data_tick(self, w: Watcher) -> list[dict[str, Any]]:
        """One read of the watched collection(s). Returns the records of the runs started."""
        from flux_flows.services import page_data  # noqa: PLC0415

        params = w.af.flow.nodes[w.node].params
        page, coll = str(params.get("page") or ""), str(params.get("collection") or "")
        on = str(params.get("on") or "added")
        sig = f"{page}|{coll}"
        try:
            folders = await asyncio.to_thread(page_data_folders, page, coll, w.af.project)
        except Exception as exc:  # noqa: BLE001 - page missing or broken: noted, tried again
            w.state["error"] = str(exc)
            return []
        w.state.pop("error", None)
        seen_path = self._seen_path(w)
        if "pages" not in w.state:
            stored: Any = None
            if seen_path is not None:
                stored = await asyncio.to_thread(_read_seen, seen_path)
            saved = cast("dict[str, Any]", stored) if isinstance(stored, dict) else {}
            if saved.get("sig") == sig and isinstance(saved.get("folders"), dict):
                w.state["pages"] = saved["folders"]
            else:  # first read = baseline, nothing fires
                base: dict[str, Any] = {}
                for project, folder in folders:
                    got = await asyncio.to_thread(page_data.read_records, folder)
                    base[str(folder)] = _seen_folder(project, got)
                w.state["pages"] = base
                await self._save_page_seen(seen_path, sig, base)
                return []
        known = cast("dict[str, dict[str, Any]]", w.state["pages"])
        todo: list[tuple[str | None, dict[str, Any], str]] = []
        changed = False
        for project, folder in folders:
            key = str(folder)
            before = known.get(key)
            tag = await asyncio.to_thread(page_data.etag, folder)
            if before is not None and before.get("etag") == tag:
                continue
            got = await asyncio.to_thread(page_data.read_records, folder)
            old = cast("dict[str, Any]", (before or {}).get("records") or {})
            for rec in got["records"]:
                if rec["rid"] not in old:
                    kind = "added"
                elif old[rec["rid"]] != rec.get("_at"):
                    kind = "changed"
                else:
                    continue
                if on == "any" or on == kind:
                    todo.append((project, rec, kind))
            known[key] = _seen_folder(project, got)
            changed = True
        if changed:
            await self._save_page_seen(seen_path, sig, known)
        if len(todo) > MAX_PAGE_FIRES:
            log.warning("page_data %s: %d enregistrements, %d runs lances", w.key, len(todo), MAX_PAGE_FIRES)
        # One run after the other: with run_policy skip_if_running two messages arriving
        # together would lose the second one.
        from flux_flows.services import engine  # noqa: PLC0415

        started: list[dict[str, Any]] = []
        for project, rec, kind in todo[:MAX_PAGE_FIRES]:
            record = await self.fire(
                w.af,
                w.node,
                {
                    "record": rec,
                    "op": kind,
                    "user": rec.get("_by"),
                    "project": project or "",
                    "page": page,
                    "collection": coll,
                },
                track=True,
            )
            started.append(record)
            w.state["last_fire"] = rec["rid"]
            if record.get("status") in runs.LIVE_STATUSES:
                await engine.manager().wait(record["run_id"])
        return started

    async def _save_page_seen(self, path: Path | None, sig: str, folders: dict[str, Any]) -> None:
        if path is None:
            return
        try:
            await asyncio.to_thread(replace_text, path, json.dumps({"sig": sig, "folders": folders}))
        except OSError as exc:
            log.warning("page data seen not saved (%s): %s", path, exc)

    async def _watch_page_data(self, w: Watcher) -> None:
        every = _every(w.af.flow.nodes[w.node].params, 10, MIN_EVERY_S)
        while True:
            try:
                await self.page_data_tick(w)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - logged, next read tries again
                w.state["error"] = str(exc)
                log.warning("page_data %s: %s", w.key, exc)
            await asyncio.sleep(every)

    async def _watch_when(self, w: Watcher) -> None:
        every = _every(w.af.flow.nodes[w.node].params, 30, MIN_EVERY_S)
        while True:
            await self.when_tick(w)
            await asyncio.sleep(every)

    # -- event.scene_opened (local, one poller per soft) -----------------------------------------
    def scene_watchers(self, soft: str) -> list[Watcher]:
        """The watchers that wait for a scene of *soft*."""
        found: list[Watcher] = []
        for w in self.watchers.values():
            if w.kind != SCENE_OPENED:
                continue
            if str(w.af.flow.nodes[w.node].params.get("soft") or "maya") == soft:
                found.append(w)
        return found

    def _arm_scene_pollers(self) -> None:
        for soft in SCENE_SOFTS:
            wanted = bool(self.scene_watchers(soft))
            task = self.scene_pollers.get(soft)
            if wanted and task is None:
                self.scene_pollers[soft] = asyncio.get_running_loop().create_task(self._poll_scenes(soft))
            elif not wanted and task is not None:
                task.cancel()
                self.scene_pollers.pop(soft, None)
                self.scene_state.pop(soft, None)

    async def scene_tick(self, soft: str) -> list[dict[str, Any]]:
        """One poll of every instance of *soft*. Returns the records of the runs started."""
        dcc = SCENE_SOFTS[soft]
        instances = await asyncio.to_thread(self.instances_fn, dcc)
        scenes: dict[int, tuple[str, int | None]] = {}
        for inst in instances:
            ctx = await asyncio.to_thread(self.context_fn, dcc, int(inst["port"]))
            scenes[int(inst["port"])] = (str(ctx.get("scene") or ""), inst.get("pid"))
        state = self.scene_state.get(soft)
        self.scene_state[soft] = {port: scene for port, (scene, _pid) in scenes.items()}
        if state is None:  # first poll = baseline
            return []
        started: list[dict[str, Any]] = []
        for port, (scene, pid) in scenes.items():
            if scene and state.get(port) != scene:
                session = {"soft": soft, "port": port, "pid": pid}
                for w in self.scene_watchers(soft):
                    w.state["last_fire"] = scene
                    started.append(await self.fire(w.af, w.node, {"scene": scene, "soft": soft, "session": session}))
        return started

    async def _poll_scenes(self, soft: str) -> None:
        while True:
            try:
                await self.scene_tick(soft)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - logged, the next poll tries again
                log.warning("scene_opened %s: %s", soft, exc)
            watchers = self.scene_watchers(soft)
            every = min((_every(w.af.flow.nodes[w.node].params, 5, MIN_SCENE_EVERY_S) for w in watchers), default=5.0)
            await asyncio.sleep(every)

    # -- event.on_publish (local) -------------------------------------------------------------------
    def _on_publish(self, signal: dict[str, Any]) -> None:
        """Listener of events.publish_done (on the loop): fire the matching OnPublish nodes."""
        from flux_flows.core import hooks  # noqa: PLC0415

        try:
            matches = hooks.matching(self.flows, signal)
        except Exception:
            log.exception("on_publish matching failed")
            return
        for af, nid, payload in matches:
            asyncio.get_running_loop().create_task(self._fire_logged(af, nid, payload))

    async def _fire_logged(self, af: ActiveFlow, nid: str, payload: dict[str, Any]) -> None:
        try:
            await self.fire(af, nid, payload)
        except Exception:
            log.exception("on_publish run of %s failed to start", af.key)

    # -- GET /flows/host -------------------------------------------------------------------------------
    def info(self) -> dict[str, Any]:
        """Body of GET /flows/host."""
        lock = (
            self.lock.info()
            if self.lock is not None
            else {"holder": None, "me": None, "is_holder": False, "since": None}
        )
        return {
            **lock,
            "enabled": enabled(),
            "running": self.running,
            "idle_reason": self.reason,
            "active_flows": [
                {"flow": af.name, "scope": af.scope, "project": af.project, "version": af.version} for af in self.flows
            ],
            "watchers": [w.info() for w in self.watchers.values()],
            "over_cap": self.skipped,
            "max_watchers": self.max_watchers,
        }


def page_data_folders(page: str, collection: str, project: str | None) -> list[tuple[str | None, Path]]:
    """[(project or None, folder)] watched by an event.page_data (sync: call it in a thread).
    A project flow: its project. A team / perso flow: the team page; a collection `per:
    project` of it is watched in every project that has the page data folder."""
    from flux_flows.infrastructure import locations, page_store  # noqa: PLC0415
    from flux_flows.services import page_data  # noqa: PLC0415
    from flux_flows.infrastructure.store import FlowStoreError  # noqa: PLC0415

    if project:
        folder, _, _ = page_data.locate(page, collection, project)
        return [(project, folder)]
    roots = locations.page_roots(None)
    scope = page_store.resolve(roots, page)
    if scope is None:
        raise FlowStoreError(f"page {page} introuvable", 404)
    spec = page_data.spec_of(page_store.read_page(roots, scope, page)["page"], collection)  # pyright: ignore[reportUnknownMemberType]
    if spec.per == "team":
        return [(None, page_data.collection_dir(roots, scope, page, spec))]
    out: list[tuple[str | None, Path]] = []
    folders = plugged_ports().folders
    projects = folders.projects_dir()
    if projects.is_dir():
        for entry in sorted(projects.iterdir()):
            folder = folders.project_setup_dir(entry.name) / "pages_data" / page / spec.id
            if entry.is_dir() and folder.is_dir():
                out.append((entry.name, folder))
    return out


def _seen_folder(project: str | None, got: dict[str, Any]) -> dict[str, Any]:
    """What is remembered of one read of a collection folder."""
    records: dict[str, Any] = {}
    for record in got["records"]:
        records[record["rid"]] = record.get("_at")
    return {"etag": got["etag"], "project": project, "records": records}


def _current_user() -> str | None:
    return plugged_ports().artists.current_user()


# -- module singleton (main.py lifespan) -------------------------------------------------------------
# The tests replace _SCHEDULER by name: it stays upper case although start and stop assign it.

_SCHEDULER: Scheduler | None = None


def get() -> Scheduler | None:
    return _SCHEDULER


def start() -> Scheduler | None:
    """Called in the lifespan (inside a try/except). None when switched off."""
    global _SCHEDULER
    if not enabled():
        log.info("[FLUX] Flows scheduler off (%s=0)", SWITCH_ENV)
        return None
    if _SCHEDULER is None:
        _SCHEDULER = Scheduler()  # pyright: ignore[reportConstantRedefinition]
    _SCHEDULER.start()
    return _SCHEDULER


async def stop() -> None:
    global _SCHEDULER
    if _SCHEDULER is not None:
        await _SCHEDULER.stop()
        _SCHEDULER = None  # pyright: ignore[reportConstantRedefinition]


def request_refresh() -> None:
    if _SCHEDULER is not None:
        _SCHEDULER.request_refresh()
