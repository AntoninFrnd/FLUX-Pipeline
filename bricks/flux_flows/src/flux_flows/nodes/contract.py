"""What a node body sees and returns (01_ARCHITECTURE §4, §5).

  body(ctx, inputs, params) -> {port: value}
  simulate(ctx, inputs, params) -> {"lines": [{kind, text_fr, path?}], "outputs": {...}}

* ``inputs``: one value per input port: the linked value, else the literal of
  ``params`` (the link wins), else the port default. Dynamic ports
  (flux.legacy_command) appear the same way. ``params``: the node's raw params.
* A body may be ``async def`` (runs on the loop: keep it short) or a plain
  function (runs in the FLOWS pool, may block, tests ``ctx.cancelled``).
* Branching: a body chooses its exec output with the key EXEC_KEY
  (``{"_exec": "else"}``); default is ``then``.
* Failure: raise NodeError (or any exception). The engine records the message
  and the values received; ``on_error`` linked = error_handled.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any, cast

EXEC_KEY = "_exec"

# A value travelling on a link or typed in a field: whatever the type of its port.
Value = Any
# The inputs, params or outputs of a node, by port name.
Values = dict[str, Value]


class NodeError(Exception):
    """A node failed in a way the artist can read. ``message`` is shown on the node."""

    def __init__(self, message: str, *, code: str | None = None, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}


def text_of(value: Value) -> str:
    """A node parameter as trimmed text: "" for None."""
    return "" if value is None else str(value).strip()


def required_text(value: Value, what: str) -> str:
    """Like text_of, but an empty text is a NodeError E_PARAM_INVALID naming *what*."""
    text = text_of(value)
    if not text:
        raise NodeError(f"{what} manquant", code="E_PARAM_INVALID")
    return text


class NodeContext:
    """Per node call view of a run. ``run`` is the engine's run (duck typed: tests may pass a
    stub with the same methods)."""

    def __init__(self, run: object, node_id: str) -> None:
        self._run = cast(Any, run)
        self.node_id = node_id

    # -- read only facts of the run ---------------------------------------------
    @property
    def run_id(self) -> str:
        return self._run.run_id

    @property
    def flow(self) -> str:
        return self._run.flow_name

    @property
    def mode(self) -> str:
        """``real`` or ``dry``."""
        return self._run.mode

    @property
    def dry(self) -> bool:
        return self._run.mode == "dry"

    @property
    def context(self) -> Values:
        """project, project_path, user, host, date, time, flow, run_id."""
        return self._run.context

    @property
    def interface(self) -> Values:
        """Values of the flow interface: defaults overridden by the trigger payload."""
        return self._run.interface

    @property
    def payload(self) -> Values:
        """Payload of the event that started the run (empty for a manual run)."""
        return getattr(self._run, "payload", None) or {}

    @property
    def interface_types(self) -> dict[str, str]:
        """Type of each interface input (str, path, dir...)."""
        types: dict[str, str] = {}
        for field in self._run.flow.interface.inputs:
            types[field.id] = field.type
        return types

    @property
    def cancelled(self) -> threading.Event:
        return self._run.cancelled

    def resolve(self, text: Value, path_field: bool = False, extra: Values | None = None) -> Value:
        """The run's resolver ({token}, ${var}, $FLUX at the head of a path field); ``extra``
        adds {keys} (data.template values)."""
        return self._run.resolve_text(text, path_field=path_field, extra=extra)

    # -- effects on the run -----------------------------------------------------
    def log(self, text: str, level: str = "info") -> None:
        self._run.node_log(self.node_id, level, text)

    def notify(self, text: str, level: str = "info", path: str | None = None) -> None:
        """Toast in the FLUX windows connected to /flows/ws."""
        self._run.notify(self.node_id, level, text, path)

    def get_variable(self, name: str) -> Value:
        return self._run.get_variable(name)

    def set_variable(self, name: str, value: Value) -> Value:
        return self._run.set_variable(name, value)

    def add_cleanup(self, fn: Callable[[], object]) -> None:
        """*fn()* runs at the end of the run, whatever its outcome (a headless session closes)."""
        self._run.add_cleanup(fn)

    # -- subflows (subflow.flow_call / flow_output) ------------------------------
    async def call_flow(self, name: str, version: Value, values: Values, flow: object = None) -> Values:
        """Run flow *name* inline (or the given *flow*: a DCC subflow node)."""
        return await self._run.call_flow(self.node_id, name, version, values, flow=flow)

    def set_output(self, ident: str, value: Value) -> None:
        self._run.set_output(ident, value)

    # -- dispatcher ---------------------------------------------------------------
    def dispatch_batch(self) -> dict[str, Any] | None:
        """The job of the innermost ForEach in mode dispatch ({"tasks": [...], title?, priority?}),
        else None. dispatcher.submit adds its tasks there; the engine sends it at ForEachEnd."""
        return self._run.dispatch_batch()
