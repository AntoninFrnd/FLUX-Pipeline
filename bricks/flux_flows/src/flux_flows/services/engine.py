"""Runs a Flow v2 (01_ARCHITECTURE §4, §5; 00_LOGIQUE §4, §14 n°1).

One exec cursor follows the exec links (a link whose target port is ``exec``). The inputs of a node are pulled
when it runs (run_values.py), its state goes to the record of the run (run_record.py).

Blocks: ForEach, For, While (Begin / End paired by End.params.begin, BLOCK_ENDS);
BreakLoop leaves the innermost loop; Sequence runs its outputs one after the
other; If, Switch and any other branching node pick their exec output with the
EXEC_KEY of their result. FlowCall runs another flow inline (child Run, depth 8).
Errors: on_error linked = error_handled (``error`` output, the flow follows it),
else the run stops in ``error``. Timeouts: ``params.timeout_s``, 120 s (600 s for
session / dcc nodes, none for the dcc publish cores); a thread cannot be killed: abandoned,
result ignored.
Cancel: ``cancelled`` flag between nodes + CancelledError on the current await.

Admission (RunManager): run_policy skip_if_running / queue (FIFO, 20 max per
flow), 4 runs at once (propositions of 01 §4). Revalidation before the run is
a minimal precheck until validate.py (P4): unknown node, missing event, V1 limits.
Sync node bodies run in the FLOWS pool (core/executors.py), never on the loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import threading
import time
import weakref
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from flux_flows.core.model import Flow, Node
from flux_flows.core.ports import FlowJob, JobRefusedError, plugged_ports
from flux_flows.infrastructure import events, runs
from flux_flows.nodes.contract import EXEC_KEY, NodeError
from flux_flows.nodes.operator import (
    BLOCK_ENDS,
    BREAK_LOOP,
    CONDITION_KEY,
    FOR_BEGIN,
    FOREACH_BEGIN,
    ITEMS_KEY,
    LIMIT_KEY,
    SEQUENCE_KEY,
    WHILE_BEGIN,
)
from flux_flows.services.run_values import (
    RunValues,
    message,
)

log = logging.getLogger("flux.flows.engine")

MAX_RUNNING = 4
MAX_QUEUE = 20
START_EVENTS = ("event.manual", "event.page_inputs", "event.button", "event.publish_request", "event.team_command")

MAX_SUBFLOW_DEPTH = 8  # 01 §8, E_SUBFLOW_CYCLE beyond
END_TYPES = frozenset(BLOCK_ENDS.values())

FlowLoader = Callable[[str, Any], Flow]  # (name, version) -> the flow of a FlowCall


class _StopRun(Exception):  # noqa: N818 - ends a run, not an error of its own
    def __init__(self, status: str, error: str) -> None:
        super().__init__(error)
        self.status, self.error = status, error


class _BreakLoop(Exception):  # noqa: N818 - a jump out of a loop, not an error
    """Raised by BreakLoop, caught by the innermost running loop."""


def base_context(user: str | None, project: str | None, flow: str, run_id: str) -> dict[str, Any]:
    """Context keys of 01 §11 (date and time stable during the run)."""
    now = datetime.now()
    project_path = None
    if project:
        folders = plugged_ports().folders
        try:
            project_path = str(folders.project_dir(project))
        except Exception:  # noqa: BLE001 - no FLUX_ROOT (tests, first launch)
            project_path = None
    return {
        "project": project,
        "project_path": project_path,
        "user": user,
        "host": socket.gethostname(),
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H-%M-%S"),
        "flow": flow,
        "run_id": run_id,
    }


def start_node_for(flow: Flow, event: str) -> str | None:
    """Node id started by *event* when it is not a node id: the button_id of an
    event.button (a page button, 04 §4), else an event type (publish_request, 04 §7)."""
    tops = sorted(flow.nodes.items())
    for nid, node in tops:
        if node.type == "event.button" and str(node.params.get("button_id") or "") == event:
            return nid
    return next((nid for nid, node in tops if node.type == f"event.{event}"), None)


def precheck(
    flow: Flow, event: str | None, mode: str = "real", project: str | None = None
) -> tuple[str | None, list[dict[str, Any]]]:
    """(start event id, blocking issues): the validation of 01 §8 (P4). A type mismatch
    does not block a dry run; warnings never block."""
    # Loaded at the call: the validation reads the scheduler, which starts runs of this engine.
    from flux_flows.services import check_net, validate  # noqa: PLC0415

    found = validate.validate(flow, check_net.Env(project=project))
    issues: list[dict[str, Any]] = [
        i.to_dict() for i in validate.errors(found, dry_run=mode == "dry") if i.code != "E_NO_EVENT"
    ]
    event_ids = [nid for nid, n in flow.nodes.items() if n.type.startswith("event.")]
    if event is not None and event not in event_ids:
        event = start_node_for(flow, event) or event
    if event is not None:
        if event not in event_ids:
            issues.append(
                {
                    "level": "error",
                    "code": "E_NO_EVENT",
                    "node": event,
                    "port": None,
                    "message_fr": f"`{event}` n'est pas un node evenement de ce flow",
                }
            )
            return None, issues
        return event, issues
    if not event_ids:
        issues.append(
            {
                "level": "error",
                "code": "E_NO_EVENT",
                "node": None,
                "port": None,
                "message_fr": "Ce flow n'a pas de node de depart",
            }
        )
        return None, issues
    event_ids.sort(key=lambda nid: (flow.nodes[nid].type not in START_EVENTS, nid))
    return event_ids[0], issues


class Run(RunValues):
    """One run of one flow. Created by RunManager.submit."""

    def __init__(
        self,
        flow: Flow,
        *,
        scope: str,
        project: str | None,
        user: str | None,
        mode: str = "real",
        draft: bool = False,
        version: int | None = None,
        base_revision: int | None = None,
        event: str | None = None,
        values: dict[str, Any] | None = None,
        folder: Path | None = None,
        context: dict[str, Any] | None = None,
        depth: int = 0,
        call_stack: tuple[str, ...] = (),
        flow_loader: FlowLoader | None = None,
        payload: dict[str, Any] | None = None,
        checked: bool = True,
    ) -> None:
        if mode not in ("real", "dry"):
            raise ValueError(f"mode inconnu '{mode}'")
        # checked=False: a probe of the scheduler (event inputs), never a real run.
        self.event_id, self.issues = precheck(flow, event, mode, project) if checked else (event, [])
        self.values = dict(values or {})
        # Payload of the event that started the run (scheduler, hooks), read by event nodes.
        self.payload = dict(payload or {})
        run_id = runs.make_run_id(user)
        record = runs.new_record(
            run_id=run_id,
            flow=flow.name,
            scope=scope,
            project=project,
            version=version,
            draft=draft,
            mode=mode,
            user=user,
            base_revision=base_revision,
            trigger={
                "event": self.event_id,
                "values": self.values,
                # P7: the page button_id (or event type) the run was asked with
                **({"button": event} if event and event != self.event_id else {}),
                # "<page>/<button>" of a page click
                **(
                    {"page_button": f"{payload['page']}/{payload['button']}"}
                    if payload and payload.get("page") and payload.get("button")
                    else {}
                ),
                **({"payload": {k: runs.preview(v) for k, v in self.payload.items()}} if self.payload else {}),
            },
        )
        super().__init__(
            flow,
            project=project,
            context={**base_context(user, project, flow.name, run_id), **(context or {})},
            values=self.values,
            user=user,
            mode=mode,
            folder=folder,
            run_id=run_id,
            record=record,
        )
        self.scope = scope
        self.cancelled = threading.Event()
        self.task: asyncio.Task[None] | None = None
        self.interrupted: str | None = None  # reason when the scheduler stops the run (lock lost, stop)
        self._cleanups: list[Callable[[], object]] = []  # closed at the end of the run (headless sessions)
        self.depth, self.call_stack = depth, tuple(call_stack)
        self._flow_loader = flow_loader  # None = the store
        self._outputs: dict[str, Any] = {}  # subflow.flow_output values
        self._loops = 0  # loops running (BreakLoop outside one = error)
        self._stop: str | None = None  # End the current chain stops at
        # Jobs of the ForEach loops in mode dispatch, innermost last.
        self._dispatch: list[dict[str, Any]] = []
        self._t0 = 0.0

    # -- subflows (02 §10) ---------------------------------------------------------
    def set_output(self, ident: str, value: Any) -> None:  # noqa: ANN401
        """Value of one output of the flow interface."""
        declared = {o.id for o in self.flow.interface.outputs}
        if ident not in declared:
            raise NodeError(f"La sortie `{ident}` n'est pas declaree dans interface.outputs du flow")
        self._outputs[ident] = value

    def outputs(self) -> dict[str, Any]:
        """The outputs set so far, a copy."""
        return dict(self._outputs)

    def _load_flow(self, name: str, version: Any) -> Flow:  # noqa: ANN401
        if self._flow_loader is not None:
            return self._flow_loader(name, version)
        # Read at the call: the tests patch the locations module.
        from flux_flows.infrastructure import locations, store  # noqa: PLC0415

        roots = locations.roots_for(user=self.user, project=self.project)
        scope = store.resolve(roots, name)
        if scope is None:
            raise NodeError(f"Flow `{name}` introuvable (perso, projet, equipe, livre)")
        number = None if version in (None, "", "current") else int(version)
        return store.read_flow(roots, scope, name, number)["flow"]

    async def call_flow(
        self,
        nid: str,
        name: str,
        version: Any,  # noqa: ANN401
        values: dict[str, Any],
        flow: Flow | None = None,
    ) -> dict[str, Any]:
        """Run flow *name* inline as a child of this run and return its outputs."""
        chain = (*self.call_stack, self.flow_name)
        if name in chain:
            raise NodeError(f"Sous-flow en boucle : {' > '.join((*chain, name))}", code="E_SUBFLOW_CYCLE")
        if self.depth + 1 > MAX_SUBFLOW_DEPTH:
            raise NodeError(f"Plus de {MAX_SUBFLOW_DEPTH} sous-flows imbriques", code="E_SUBFLOW_CYCLE")
        try:
            if flow is None:  # a DCC subflow node hands its flow (dcc_nodes.py)
                flow = await asyncio.to_thread(self._load_flow, name, version)
        except NodeError:
            raise
        except Exception as exc:  # noqa: BLE001 - whatever the read raises becomes a node error
            raise NodeError(f"Flow `{name}` illisible : {message(exc)}") from None
        manual = sorted(nid_ for nid_, n in flow.nodes.items() if n.type == "event.manual")
        if not manual:
            raise NodeError(f"Le flow `{name}` n'a pas de node Manual : il ne peut pas etre appele")
        context = {k: v for k, v in self.context.items() if k not in ("flow", "run_id")}
        child = Run(
            flow,
            scope=self.scope,
            project=self.project,
            user=self.user,
            mode=self.mode,
            event=manual[0],
            values=values,
            folder=None,
            context=context,
            depth=self.depth + 1,
            call_stack=chain,
            flow_loader=self._flow_loader,
        )
        child.cancelled = self.cancelled
        child._cleanups = self._cleanups  # a session opened in a subflow lives until the end of the caller
        errors = [i for i in child.issues if i.get("level") == "error"]
        if errors:
            raise NodeError(f"Le flow `{name}` a des erreurs : {errors[0]['message_fr']}")
        self.node_log(nid, "info", f"appelle {name} (run {child.run_id})")
        try:
            await child._chain(child.event_id)
        except _StopRun as stop:
            raise NodeError(f"sous-flow {name} : {stop.error}") from None
        finally:
            for line in child.record["report"]:
                if line.get("kind") != "limits":
                    self.record["report"].append({**line, "node": f"{nid}/{line.get('node')}"})
        return {"run_id": child.run_id, **child._outputs}

    # -- exec -------------------------------------------------------------------------
    def _check_cancel(self) -> None:
        if self.cancelled.is_set():
            raise asyncio.CancelledError()

    async def _chain(self, start: str | None, stop_at: str | None = None) -> None:
        seen: set[str] = set()
        current = start
        saved, self._stop = self._stop, stop_at
        try:
            while current is not None and current != stop_at:
                if current in seen:
                    raise _StopRun("error", f"{current} : boucle de liens exec hors d'un bloc")
                seen.add(current)
                self._check_cancel()
                current = await self._exec_node(current)
        finally:
            self._stop = saved

    def _fail(self, nid: str, exc: BaseException, got: dict[str, Any]) -> str | None:
        msg = message(exc)
        handler = self._exec_next.get((nid, "on_error"))
        if handler is not None:
            self._set_state(nid, "error_handled", msg, got)
            self._exec_out[nid] = (tuple(self._frames), {"error": msg})
            self.node_log(nid, "error", f"erreur geree : {msg}")
            return handler
        self._set_state(nid, "error", msg, got)
        self.node_log(nid, "error", msg)
        raise _StopRun("error", f"{nid} : {msg}")

    async def _exec_node(self, nid: str) -> str | None:
        got: dict[str, Any] = {}
        try:
            node, spec = self._spec(nid)
        except NodeError as exc:
            self._set_state(nid, "running")
            return self._fail(nid, exc, got)
        if node.bypass:
            self._set_state(nid, "skipped")
            self._exec_out[nid] = (tuple(self._frames), {})
            return self._exec_next.get((nid, "then"))
        if node.type in END_TYPES:
            self._set_state(nid, "running")
            return self._fail(nid, NodeError(f"{spec.label} atteint hors de sa boucle"), got)
        self._set_state(nid, "running")
        try:
            params = self._params(node, spec)
            await self._inputs(nid, node, spec, got, params)
            outs = await self._invoke(nid, node, spec, got, params)
        except asyncio.CancelledError:
            self._set_state(nid, "cancelled")
            raise
        except Exception as exc:  # noqa: BLE001 - a node body may raise anything
            return self._fail(nid, exc, got)
        branch = outs.pop(EXEC_KEY, None) or "then"
        if node.type in BLOCK_ENDS:
            return await self._loop(nid, node, outs, got)
        if node.type == BREAK_LOOP:
            if not self._loops:
                return self._fail(nid, NodeError("BreakLoop hors d'une boucle"), got)
            self._set_state(nid, "ok")
            raise _BreakLoop()
        sequence = outs.pop(SEQUENCE_KEY, None)
        self._exec_out[nid] = (tuple(self._frames), outs)
        self._set_state(nid, "ok")
        if sequence is not None:
            # operator.sequence: each output in order, one after the other (A3).
            for out_port in sequence:
                nxt = self._exec_next.get((nid, out_port))
                if nxt is not None:
                    await self._chain(nxt, stop_at=self._stop)
            return None
        return self._exec_next.get((nid, branch))

    def _end_of(self, begin: str, begin_type: str) -> str | None:
        end_type = BLOCK_ENDS[begin_type]
        ends: list[str] = []
        for nid, node in self.nodes.items():
            if node.type == end_type and node.params.get("begin") == begin:
                ends.append(nid)
        return min(ends, default=None)

    async def _condition(self, bid: str, node: Node) -> bool:
        if (bid, "condition") in self._data_in:
            value = await self._pull(bid, "condition")
        else:
            value = node.params.get("condition")
        if not isinstance(value, bool):
            raise NodeError(f"While attend un booleen, recu {value!r} : utilise Compare")
        return value

    def dispatch_batch(self) -> dict[str, Any] | None:
        """The job of the innermost ForEach in dispatch mode, None outside one."""
        return self._dispatch[-1] if self._dispatch else None

    async def _dispatch_send(self, end: str, batch: dict[str, Any]) -> str:
        """Send the job of a dispatch loop; dry run = described, nothing sent."""
        tasks = batch["tasks"]
        if self.mode == "dry":
            self.record["report"].append(
                {"node": end, "kind": "dispatch", "text_fr": f"enverrait un job de {len(tasks)} tache(s) au dispatcher"}
            )
            return f"dry:{end}"
        c = self.context
        path = c.get("project_path")
        job = FlowJob(
            title=str(batch.get("title") or self.flow_name),
            user=str(c.get("user") or ""),
            project=str(c.get("project") or ""),
            project_path=Path(path) if path else None,
            tasks=tasks,
            priority=int(batch.get("priority") or 100),
            metadata={"flow": self.flow_name, "run": self.run_id},
        )
        try:
            result = await asyncio.to_thread(plugged_ports().jobs.send, job)
        except JobRefusedError as exc:
            raise NodeError(str(exc), code="E_DISPATCH") from None
        self.node_log(end, "info", f"job {result['job_id']} envoye ({result['backend']}, {len(tasks)} tache(s))")
        return result["job_id"]

    async def _loop(self, bid: str, node: Node, outs: dict[str, Any], got: dict[str, Any]) -> str | None:
        """ForEach, For and While blocks: body = chain from ``loop`` up to the End."""
        kind = node.type
        end = self._end_of(bid, kind)
        if end is None:
            return self._fail(bid, NodeError(f"Le bloc {bid} n'a pas de End"), got)
        body = self._exec_next.get((bid, "loop"))
        items: list[Any] = outs.pop(ITEMS_KEY, None) or []
        cond = bool(outs.pop(CONDITION_KEY, False))
        limit = int(outs.pop(LIMIT_KEY, 0) or 0)
        collect = kind == FOREACH_BEGIN and (end, "collect") in self._data_in
        results: list[Any] = []
        if kind != WHILE_BEGIN:
            self.node_log(bid, "info", f"{len(items)} tour(s)")
        index = 0
        self._loops += 1
        batch: dict[str, Any] | None = None
        if kind == FOREACH_BEGIN and str(node.params.get("mode") or "") == "dispatch":
            batch = {"tasks": []}
        if batch is not None:
            self._dispatch.append(batch)
        try:
            while True:
                if kind == WHILE_BEGIN:
                    if not cond:
                        break
                    if self.mode == "dry" and index >= 1:  # 02 §5: evaluated once, never loops
                        self.record["report"].append(
                            {"node": bid, "kind": "loop", "text_fr": "essai a blanc : un seul tour du While"}
                        )
                        break
                    if index >= limit:
                        return self._fail(
                            bid,
                            NodeError(f"While : {limit} tours sans sortie (max_iterations) : la condition reste vraie"),
                            got,
                        )
                    turn: dict[str, Any] = {"index": index}
                elif index >= len(items):
                    break
                elif kind == FOR_BEGIN:
                    turn = {"index": items[index]}
                else:
                    turn = {"item": items[index], "index": index, "count": len(items)}
                self._check_cancel()
                self._frames.append((bid, index))
                broke = False
                try:
                    self._exec_out[bid] = (tuple(self._frames), turn)
                    try:
                        if body is not None and body != end:
                            await self._chain(body, stop_at=end)
                    except _BreakLoop:
                        broke = True
                        self.node_log(bid, "info", f"BreakLoop au tour {index}")
                    if not broke:
                        try:
                            if collect:
                                results.append(await self._pull(end, "collect"))
                            if kind == WHILE_BEGIN:
                                cond = await self._condition(bid, node)
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:  # noqa: BLE001 - whatever the pulled nodes raise ends the loop
                            self._set_state(end, "running")
                            return self._fail(end, exc, {})
                finally:
                    self._frames.pop()
                index += 1
                if broke:
                    break
        finally:
            self._loops -= 1
            if batch is not None:
                self._dispatch.pop()
        job_id = ""
        if batch is not None:
            if batch["tasks"]:
                try:
                    job_id = await self._dispatch_send(end, batch)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - whatever the dispatcher raises fails the End node
                    self._set_state(end, "running")
                    return self._fail(end, exc, {})
            else:
                self.node_log(end, "info", "mode dispatch : aucun Submit dans la boucle, rien a envoyer")
        final = {"count": len(items)} if kind == FOREACH_BEGIN else {"index": index}
        self._exec_out[bid] = (tuple(self._frames), final)
        self._set_state(bid, "ok")
        self._set_state(end, "running")
        self._exec_out[end] = (
            tuple(self._frames),
            {"results": results, "job_id": job_id} if kind == FOREACH_BEGIN else {},
        )
        self._set_state(end, "ok")
        return self._exec_next.get((end, "done"))

    # -- lifecycle --------------------------------------------------------------------
    def _close(self, status: str, error: str | None = None) -> None:
        with self._lock:
            self.record["status"] = status
            self.record["error"] = error
            self.record["ended"] = runs.now_iso()
            if self._outputs:  # flow_output values, read by the page widgets fed by this flow (P7)
                self.record["outputs"] = {k: runs.output_value(v) for k, v in self._outputs.items()}
            if self._t0:
                self.record["duration_ms"] = int((time.monotonic() - self._t0) * 1000)
            self._dirty = True

    async def refuse(self, status: str, error: str) -> None:
        """Close a run that never started (refused, skipped)."""
        self.record["issues"] = self.issues
        self._close(status, error)
        await self._write()
        events.emit(self._finished_msg())

    async def execute(self) -> None:
        """Run the chain from the start event and close the record, whatever happens."""
        self._t0 = time.monotonic()
        with self._lock:
            self.record["status"] = "running"
            self.record["started"] = runs.now_iso()
        events.emit(
            self._msg(
                "run_started",
                scope=self.scope,
                mode=self.mode,
                user=self.user,
                trigger=self.record["trigger"],
                version=self.record["version"],
                draft=self.record["draft"],
            )
        )
        await self._write()
        ticker = asyncio.create_task(self._ticker())
        status, error = "ok", None
        try:
            await self._chain(self.event_id)
        except _StopRun as stop:
            status, error = stop.status, stop.error
        except asyncio.CancelledError:
            status, error = ("interrupted", self.interrupted) if self.interrupted else ("cancelled", "annule")
            task = asyncio.current_task()
            if task is not None:
                task.uncancel()
            with self._lock:
                for entry in self.record["nodes"].values():
                    if entry.get("state") == "running":
                        entry["state"] = "cancelled"
        except Exception as exc:
            log.exception("run %s crashed", self.run_id)
            status, error = "error", f"erreur interne du moteur : {message(exc)}"
        finally:
            ticker.cancel()
            await self._run_cleanups()
            self._close(status, error)
            self._flush_pushes()
            await self._write()
            events.emit(self._finished_msg())

    def add_cleanup(self, fn: Callable[[], object]) -> None:
        """Call *fn()* at the end of the run, whatever its outcome (01 §4 ``finally``)."""
        self._cleanups.append(fn)

    async def _run_cleanups(self) -> None:
        while self._cleanups:
            fn = self._cleanups.pop()
            try:
                await asyncio.wait_for(asyncio.to_thread(fn), 30.0)
            except Exception as exc:  # noqa: BLE001 - a cleanup never changes the run status
                log.warning("run %s: cleanup failed: %s", self.run_id, exc)

    def stop_reason(self) -> tuple[str, str]:
        """(status, error) of a run stopped before its start."""
        return ("interrupted", self.interrupted) if self.interrupted else ("cancelled", "annule avant le depart")

    def interrupt(self, reason: str) -> None:
        """Stop the run as ``interrupted`` (host lock lost, backend stop: 01 §9)."""
        self.interrupted = reason
        self.cancel()

    def cancel(self) -> None:
        """Ask the run to stop, between nodes and on the current await."""
        self.cancelled.set()
        if self.task is not None and not self.task.done():
            self.task.cancel()


class RunManager:
    """Admission and concurrency of the runs of one event loop."""

    def __init__(self, max_running: int = MAX_RUNNING, max_queue: int = MAX_QUEUE) -> None:
        self.max_queue = max_queue
        self._slots = asyncio.Semaphore(max_running)
        self._flow_locks: dict[str, asyncio.Lock] = {}
        self._by_flow: dict[str, list[Run]] = defaultdict(list)
        self.live: dict[str, Run] = {}
        self.finished: dict[str, dict[str, Any]] = {}  # recent records, for runs without a folder

    @staticmethod
    def _key(run: Run) -> str:
        return f"{run.scope}|{run.project or ''}|{run.flow_name}"

    async def submit(self, run: Run) -> dict[str, Any]:
        """Admit *run*: refused / skipped records are closed at once, else it is queued."""
        if run.event_id is None or any(i.get("level") == "error" for i in run.issues):
            await run.refuse("refused", "le flow a des erreurs")
            self._remember(run)
            return run.record
        key = self._key(run)
        busy = self._by_flow[key]
        if busy and (run.flow.run_policy == "skip_if_running" or len(busy) > self.max_queue):
            why = (
                "deja en cours (run_policy skip_if_running)"
                if run.flow.run_policy == "skip_if_running"
                else f"file pleine ({self.max_queue} runs en attente)"
            )
            await run.refuse("skipped", why)
            self._remember(run)
            return run.record
        busy.append(run)
        self.live[run.run_id] = run
        run.task = asyncio.create_task(self._drive(run, key))
        return run.record

    async def _drive(self, run: Run, key: str) -> None:
        lock = self._flow_locks.setdefault(key, asyncio.Lock())
        try:
            async with lock, self._slots:
                if run.cancelled.is_set():
                    await run.refuse(*run.stop_reason())
                else:
                    await run.execute()
        except asyncio.CancelledError:  # cancelled while queued
            await run.refuse(*run.stop_reason())
        finally:
            if run in self._by_flow[key]:
                self._by_flow[key].remove(run)
            self.live.pop(run.run_id, None)
            self._remember(run)
            if run.folder is not None:
                with contextlib.suppress(OSError):
                    await asyncio.to_thread(runs.purge, run.folder, run.flow_name)

    def _remember(self, run: Run) -> None:
        self.finished[run.run_id] = run.record
        while len(self.finished) > 100:
            self.finished.pop(next(iter(self.finished)))

    def get(self, run_id: str) -> dict[str, Any] | None:
        """Record of a live or recent run, a live one copied under its lock."""
        run = self.live.get(run_id)
        if run is not None:
            return run.record_copy()
        return self.finished.get(run_id)

    def run(self, run_id: str) -> Run | None:
        """The live run, None once it is closed."""
        return self.live.get(run_id)

    def cancel(self, run_id: str) -> str | None:
        """ "cancelling", or None when there is no live run to stop."""
        run = self.live.get(run_id)
        if run is None or run.record["status"] not in runs.LIVE_STATUSES:
            return None
        run.cancel()
        return "cancelling"

    def running(self) -> list[dict[str, Any]]:
        """Summaries of the live runs."""
        return [runs.summary(r.record) for r in self.live.values()]

    async def wait(self, run_id: str) -> dict[str, Any]:
        """Wait for a run to close (tests)."""
        run = self.live.get(run_id)
        if run is not None and run.task is not None:
            await asyncio.shield(run.task)
        return self.get(run_id) or {}


_MANAGERS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, RunManager] = weakref.WeakKeyDictionary()


def manager() -> RunManager:
    """The RunManager of the running loop (one backend = one loop; tests get one per loop)."""
    loop = asyncio.get_running_loop()
    mgr = _MANAGERS.get(loop)
    if mgr is None:
        mgr = _MANAGERS[loop] = RunManager()
    return mgr
