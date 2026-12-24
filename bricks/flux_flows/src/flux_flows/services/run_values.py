"""The values of a run: its variables, and the inputs of a node pulled through the data links.

  * source without exec link in (pure node, or an ``exec?`` reader left out of the chain): evaluated on demand,
    memoised per run and per loop turn;
  * source already executed: its last outputs (those of the current loop turn);
  * source in the exec chain but not executed yet: "donnee lue avant d'etre produite"; a body node read after its
    End: refused (use End.results).
Memo validity = the loop frames the value depends on are still the current ones, plus the variable write counter when
a variable was read. Params and unlinked literals go through resolver.py when the node runs; a value that came
through a link is never resolved again. A node that takes too long is abandoned: a thread cannot be killed.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import inspect
import logging
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import Executor
from pathlib import Path
from typing import Any, cast

from flux_flows.core import resolver
from flux_flows.core.model import SUBNET_TYPE, Flow, Node
from flux_flows.nodes import registry
from flux_flows.nodes.contract import NodeContext, NodeError
from flux_flows.nodes.data import cast_literal
from flux_flows.nodes.registry import NodeSpec
from flux_flows.nodes.subflow import FLOW_CALL, FLOW_OUTPUT
from flux_flows.services import page_inputs
from flux_flows.services.page_inputs import PAGE_NODE
from flux_flows.services.run_record import RunRecord

log = logging.getLogger("flux.flows.engine")

SET_VARIABLE = "data.set_variable"

DEFAULT_TIMEOUT_S = 120.0
DCC_TIMEOUT_S = 600.0
PUBLISH_CORE_SUFFIX = "_publish_core"  # dcc.<p>_publish_core: no engine timeout (P8 n°1)
_TEXT_TYPES = ("str", "path", "dir", "pattern", "any", "dcc_node", "list[str]", "list[path]", "list[any]")
Frames = tuple[tuple[str, int], ...]


def pool() -> Executor:
    # Only a run needs the thread pool: validating or listing flows creates none.
    from flux_runtime.pools import FLOWS  # noqa: PLC0415

    return FLOWS


def message(exc: BaseException) -> str:
    if isinstance(exc, NodeError):
        return exc.message
    text = str(exc)
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


class RunValues(RunRecord):
    """The variables of a run and the values its links carry."""

    def __init__(
        self,
        flow: Flow,
        *,
        project: str | None,
        context: dict[str, Any],
        values: dict[str, Any],
        user: str | None,
        mode: str,
        folder: Path | None,
        run_id: str,
        record: dict[str, Any],
    ) -> None:
        super().__init__(flow, user=user, mode=mode, folder=folder, run_id=run_id, record=record)
        self.project = project
        self.context = context
        self.interface = {i.id: i.default for i in flow.interface.inputs}
        self.interface.update({key: val for key, val in values.items() if key in self.interface})
        self._var_types = {v.name: v.type for v in flow.variables}
        self._variables = {v.name: v.default for v in flow.variables if v.default is not None}
        self._var_writes = 0

        self._frames: list[tuple[str, int]] = []
        self._exec_out: dict[str, tuple[Frames, dict[str, Any]]] = {}
        self._memo: dict[str, tuple[Frames, int | None, dict[str, Any]]] = {}
        self._dep_stack: list[dict[str, Any]] = []
        self._evaluating: set[str] = set()
        self._index_links(flow)

    def _index_links(self, flow: Flow) -> None:
        """Indexes of the top level network (a subnet does not run yet)."""
        self.nodes = flow.nodes
        self._exec_next: dict[tuple[str, str], str] = {}
        self._data_in: dict[tuple[str, str], tuple[str, str]] = {}
        self._data_ports: dict[str, list[str]] = defaultdict(list)
        self._exec_targets: set[str] = set()
        for link in flow.links:
            src, sport = link.from_.split(".", 1)
            dst, dport = link.to.split(".", 1)
            if dport == "exec":
                self._exec_next.setdefault((src, sport), dst)  # one link per exec output
                self._exec_targets.add(dst)
                continue
            if (dst, dport) not in self._data_in:
                self._data_ports[dst].append(dport)
            self._data_in[(dst, dport)] = (src, sport)

    # -- variables ---------------------------------------------------------------
    # Any around variables, texts and outputs: a flow value has whatever type its nodes give it.
    def get_variable(self, name: str) -> Any:  # noqa: ANN401
        """Current value of a flow variable."""
        if name not in self._var_types:
            raise NodeError(f"Variable inconnue `{name}` : declare-la dans le flow")
        self._note_dep((), True)
        if name not in self._variables:
            raise NodeError(f"La variable `{name}` est lue mais jamais ecrite")
        return self._variables[name]

    def set_variable(self, name: str, value: Any) -> Any:  # noqa: ANN401
        """Store *value* in a flow variable, cast to its declared type."""
        kind = self._var_types.get(name)
        if kind is None:
            raise NodeError(f"Variable inconnue `{name}` : declare-la dans le flow")
        converted = (
            value
            if kind in ("any",) or kind.startswith("session")
            else cast_literal("list" if kind.startswith("list[") else kind, value)
        )
        self._variables[name] = converted
        self._var_writes += 1
        return converted

    # -- resolver (01 §11) ---------------------------------------------------------
    def _lookup_var(self, name: str) -> Any:  # noqa: ANN401
        """${name}: flow variable first, then interface value; KeyError if neither."""
        if name in self._var_types:
            return self.get_variable(name)
        if name in self.interface:
            return self.interface[name]
        raise KeyError(name)

    def resolve_text(
        self,
        text: Any,  # noqa: ANN401
        path_field: bool = False,
        extra: dict[str, Any] | None = None,
    ) -> Any:  # noqa: ANN401
        """The run's resolver on *text*; *extra* adds {keys}."""
        context = {**self.context, **extra} if extra else self.context
        return resolver.resolve(
            text, context, self._lookup_var, list(self._var_types) + list(self.interface), path_field=path_field
        )

    def _params(self, node: Node, spec: NodeSpec) -> dict[str, Any]:
        """The node's params with their texts resolved (spec.raw names left as typed)."""
        kinds = {p.name: p.type for p in (*spec.params, *spec.inputs)}
        out: dict[str, Any] = {}
        for key, val in node.params.items():
            kind = kinds.get(key, "any")
            if key in spec.raw or kind not in _TEXT_TYPES:
                out[key] = val
            elif isinstance(val, str):
                out[key] = self.resolve_text(val, path_field=kind in ("path", "dir"))
            elif isinstance(val, list) and kind.startswith("list["):
                out[key] = self._resolve_items(cast("list[object]", val), path_field=kind == "list[path]")
            else:
                out[key] = val
        return out

    def _resolve_items(self, items: list[object], *, path_field: bool) -> list[object]:
        """A list of texts with each one resolved; a list holding anything else is left as typed."""
        if not all(isinstance(item, str) for item in items):
            return items
        return [self.resolve_text(item, path_field=path_field) for item in items]

    async def evaluate_inputs(self, nid: str) -> dict[str, Any]:
        """Inputs of node *nid* pulled from their pure sources (event.when condition,
        event.new_file folder): the scheduler probes an event without running the flow."""
        node, spec = self._spec(nid)
        got: dict[str, Any] = {}
        params = self._params(node, spec)
        await self._inputs(nid, node, spec, got, params)
        return {**params, **got}

    # -- memo dependencies -------------------------------------------------------
    def _note_dep(self, frames: Frames, reads_vars: bool) -> None:
        if not self._dep_stack:
            return
        top = self._dep_stack[-1]
        if len(frames) > len(top["frames"]):
            top["frames"] = frames
        top["vars"] = top["vars"] or reads_vars

    def _frames_valid(self, frames: Frames) -> bool:
        return tuple(self._frames[: len(frames)]) == frames

    # -- calling a body ------------------------------------------------------------
    def _spec(self, nid: str) -> tuple[Node, NodeSpec]:
        node = self.nodes.get(nid)
        if node is None:
            raise NodeError(f"Le node `{nid}` n'existe pas")
        if node.type == SUBNET_TYPE:
            raise NodeError("Un subnet ne s'execute pas encore (P3)")
        spec = registry.get_node(node.type)
        if spec is None:
            raise NodeError(f"Le node `{node.type}` est introuvable ou casse")
        return node, spec

    def _timeout(self, node: Node, spec: NodeSpec) -> float | None:
        raw = node.params.get("timeout_s")
        with contextlib.suppress(TypeError, ValueError):
            if raw is not None and float(raw) > 0:
                return float(raw)
        if spec.type == FLOW_CALL or spec.subflow:
            return None  # the called flow's nodes have their own timeouts
        if spec.type.startswith("dcc.") and spec.type.endswith(PUBLISH_CORE_SUFFIX):
            return None  # P8 n°1: like v1, only the soft client's own timeout (a long cache cooks)
        return DCC_TIMEOUT_S if spec.family in ("session", "dcc") else DEFAULT_TIMEOUT_S

    async def _invoke(
        self, nid: str, node: Node, spec: NodeSpec, inputs: dict[str, Any], params: dict[str, Any]
    ) -> dict[str, Any]:
        ctx = NodeContext(self, nid)
        simulated = self.mode == "dry" and spec.effect
        # A loaded spec always has the body the mode asks for.
        fn = cast("Callable[..., Any]", spec.simulate if simulated else spec.func)
        timeout = self._timeout(node, spec)
        threaded = not inspect.iscoroutinefunction(fn)
        if threaded:
            loop = asyncio.get_running_loop()
            pending = loop.run_in_executor(pool(), functools.partial(fn, ctx, inputs, dict(params)))
        else:
            pending = fn(ctx, inputs, dict(params))
        try:
            result: Any = await asyncio.wait_for(pending, timeout)
        except TimeoutError:
            if threaded:
                self.node_log(nid, "warn", "le thread du node est abandonne : son resultat sera ignore")
            raise NodeError(f"timeout ({timeout:g} s)") from None
        result = result or {}
        if not isinstance(result, dict):
            raise NodeError("le node n'a pas rendu de dictionnaire de sorties")
        outputs = cast("dict[str, Any]", result)
        if simulated:
            lines: list[dict[str, Any]] = outputs.get("lines") or []
            for line in lines:
                self.record["report"].append({"node": nid, **line})
            if nid not in self.record["nodes_simulated"]:
                self.record["nodes_simulated"].append(nid)
            return dict(outputs.get("outputs") or {})
        return outputs

    async def _inputs(
        self, nid: str, node: Node, spec: NodeSpec, got: dict[str, Any], params: dict[str, Any]
    ) -> dict[str, Any]:
        declared = {p.name: p for p in spec.inputs if p.type != "exec"}
        params_of = {p.name for p in spec.params}
        for name in list(declared) + [p for p in self._data_ports.get(nid, []) if p not in declared]:
            if (nid, name) in self._data_in:
                got[name] = await self._pull(nid, name)
                if name not in declared and name in params_of:
                    params[name] = got[name]  # promoted param: the body reads params
            elif name in params:
                got[name] = params[name]
            else:
                got[name] = declared[name].default if name in declared else None
        for p in declared.values():
            # Dry run: an Instance without an open instance gives a null session, the DCC
            # nodes behind it are skipped by their simulate / readers (01 §5).
            if self.mode == "dry" and p.type.startswith("session[") and got.get(p.name) is None:
                continue
            # A FlowOutput may give back an empty value it received (nothing found, a skipped
            # Instance in a dry run); a SetVariable may store one (T1: StrJoin of no issue = "",
            # the variable type still checks it). An unlinked one is E_REQUIRED_EMPTY at validation.
            if spec.type in (FLOW_OUTPUT, SET_VARIABLE) and (nid, p.name) in self._data_in:
                continue
            if p.required and got.get(p.name) in (None, ""):
                raise NodeError(f"{spec.label} attend `{p.name}` : relie un lien ou saisis une valeur")
        return got

    # -- data -------------------------------------------------------------------------
    async def _pull(self, nid: str, port: str) -> Any:  # noqa: ANN401
        snode, sport = self._data_in[(nid, port)]
        outputs = await self._source_outputs(snode, nid)
        value = outputs.get(sport)
        self._link_value(f"{snode}.{sport}->{nid}.{port}", value)
        return value

    async def _source_outputs(self, snode: str, reader: str) -> dict[str, Any]:
        if snode in self._exec_out:
            frames, outs = self._exec_out[snode]
            if not self._frames_valid(frames):
                raise NodeError(
                    f"{reader} lit {snode}, d'un autre tour de boucle ou d'une boucle finie : utilise results de End"
                )
            self._note_dep(frames, False)
            return outs
        node, spec = self._spec(snode)
        if node.type == PAGE_NODE:
            # A Page node that did not start this run gives the page defaults.
            return await self._page_defaults(snode, node)
        if spec.family == "event":
            raise NodeError(f"{reader} lit l'evenement {snode}, qui n'a pas declenche ce run")
        if snode in self._exec_targets:
            raise NodeError(f"{reader} lit {snode}, qui n'est pas execute avant lui (donnee lue avant d'etre produite)")
        return await self._eval_pure(snode, node, spec)

    async def _page_defaults(self, nid: str, node: Node) -> dict[str, Any]:
        memo = self._memo.get(nid)
        if memo is not None:
            return memo[2]
        page = await asyncio.to_thread(page_inputs.load_page, str(node.params.get("page") or ""), self.project)
        outs = page_inputs.node_outputs(node, page, {})
        self._memo[nid] = ((), None, outs)
        return outs

    async def _eval_pure(self, nid: str, node: Node, spec: NodeSpec) -> dict[str, Any]:
        if node.bypass:
            return {}
        memo = self._memo.get(nid)
        if memo is not None:
            frames, var_count, outs = memo
            if self._frames_valid(frames) and (var_count is None or var_count == self._var_writes):
                self._note_dep(frames, var_count is not None)
                return outs
        if nid in self._evaluating:
            raise NodeError(f"Boucle de liens data autour de {nid}")
        self._evaluating.add(nid)
        self._dep_stack.append({"frames": (), "vars": False})
        self._set_state(nid, "running")
        got: dict[str, Any] = {}
        try:
            params = self._params(node, spec)
            await self._inputs(nid, node, spec, got, params)
            outs = await self._invoke(nid, node, spec, got, params)
        except asyncio.CancelledError:
            self._set_state(nid, "cancelled")
            raise
        except Exception as exc:  # noqa: BLE001 - a node body may raise anything
            msg = message(exc)
            self._set_state(nid, "error", msg, got)
            raise NodeError(f"{nid} a echoue : {msg}") from None
        finally:
            self._evaluating.discard(nid)
            dep = self._dep_stack.pop()
        self._memo[nid] = (dep["frames"], self._var_writes if dep["vars"] else None, outs)
        self._note_dep(dep["frames"], dep["vars"])
        self._set_state(nid, "ok")
        return outs
