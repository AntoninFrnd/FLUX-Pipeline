"""DCC nodes shipped as locked subflows, like Houdini HDAs (01 §12, 03 §8, decisions 18 and 19).

A flow with ``node_type`` is a node of the catalogue: its interface inputs are the node's ports (``select``
inputs = settings with choices), its interface outputs the node's outputs. The engine runs it inline like a
FlowCall (working file, started at its event.manual); double click in the editor enters it, read only.

* shipped: ``flux_flows/shipped/dcc/<soft>/<name>.flow.yml`` (in the exe, never written);
* team: ``config/extensions/flows/<name>.flow.yml`` with the same node_type ("Deverrouiller", Team TD) replaces
  the shipped node for the whole team; deleting it ("Revenir au defaut") brings the shipped one back.

A team flow whose node_type no shipped flow has is a team node built from nodes (the flows of an extension
bridge: bridges/flow_templates.py). Flags (session, live_only, licence, effect, destructive, icon) come from
the core leaf ``<node_type>_core`` when there is one (the Python node inside, hidden from Tab / Shelf).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from flux_flows.core.model import Flow, FlowSchemaError, InterfaceInput, Node, iter_nodes, load_flow_text
from flux_flows.infrastructure import locations
from flux_flows.infrastructure.store import SUFFIX
from flux_flows.nodes import registry
from flux_flows.nodes.contract import NodeContext, Value, Values
from flux_flows.nodes.registry import NodeSpec, Port, port

DCC_DIR = "dcc"
# The team folder may sit on the share: it is scanned at most this often.
RESCAN_S = 2.0

# (scope, path, mtime, size) of every flow file read: any change means a new index.
Signature = tuple[tuple[str, str, int, int], ...]


@dataclass
class DccFlow:
    name: str
    scope: str  # shipped | team
    path: Path
    flow: Flow
    shipped_path: Path | None = None  # the shipped original of a team copy


@dataclass
class _Cache:
    signature: Signature | None
    index: dict[str, DccFlow]
    scanned_at: float


_LOCK = threading.Lock()
_CACHE = _Cache(None, {}, 0.0)


def specs() -> dict[str, NodeSpec]:
    found: dict[str, NodeSpec] = {}
    for node_type, entry in index().items():
        try:
            found[node_type] = spec_for(entry)
        except Exception:  # noqa: BLE001  <one broken DCC flow never hides the catalogue>
            continue
    return found


def get_spec(node_type: str) -> NodeSpec | None:
    entry = index().get(node_type)
    return None if entry is None else spec_for(entry)


def index() -> dict[str, DccFlow]:
    """{node_type: DccFlow}, the team copy winning over the shipped flow; re-read when a file changes."""
    with _LOCK:
        if _CACHE.signature is not None and time.monotonic() - _CACHE.scanned_at < RESCAN_S:
            return dict(_CACHE.index)

    files = _files()
    signature = _signature(files)
    with _LOCK:
        if signature == _CACHE.signature:
            _CACHE.scanned_at = time.monotonic()
            return dict(_CACHE.index)

    found = _read(files)
    with _LOCK:
        _CACHE.signature, _CACHE.index, _CACHE.scanned_at = signature, found, time.monotonic()
    return dict(found)


def reset_cache() -> None:
    with _LOCK:
        _CACHE.signature, _CACHE.index, _CACHE.scanned_at = None, {}, 0.0


def shipped_dcc_dir() -> Path:
    return locations.shipped_dir() / DCC_DIR


def shipped_file(name: str) -> Path | None:
    """shipped/dcc/<soft>/<name>.flow.yml, None when *name* is not a shipped DCC node."""
    folder = shipped_dcc_dir()
    if not folder.is_dir():
        return None
    matches = sorted(folder.glob(f"*/{name}{SUFFIX}"))
    return matches[0] if matches else None


def spec_for(entry: DccFlow) -> NodeSpec:
    """The NodeSpec of a DCC flow: ports from its interface, flags from its core leaf."""
    flow = entry.flow
    node_type = flow.node_type or ""
    core = registry.get_core(f"{node_type}_core")
    # Icon, Shelf rank and aliases: a team node without its own core borrows those of a node inside.
    look = core or _inner_look(flow)

    inputs = [port("exec", "exec", required=True)]
    params: list[Port] = []
    core_ports: dict[str, Port] = {}
    if core is not None:
        for core_port in (*core.inputs, *core.params):
            core_ports[core_port.name] = core_port
    for item in flow.interface.inputs:
        required = item.type.startswith("session[")
        node_port = _interface_port(item, required, core_ports.get(item.id))
        (params if item.type == "select" else inputs).append(node_port)

    outputs = [port("then", "exec"), port("on_error", "exec")]
    for output in flow.interface.outputs:
        label = output.label or output.id
        outputs.append(port(output.id, output.type, label, label))
    outputs.append(port("run_id", "str", "Run interne du node", "Inner run of the node"))

    effect = bool(core.effect) if core else _has_effect(flow)
    body = _body(entry)

    async def simulate(ctx: NodeContext, inputs: Values, params: Values) -> Values:
        # The inner flow runs in dry mode too: its report lines are merged by call_flow.
        return {"lines": [], "outputs": await body(ctx, inputs, params)}

    spec = NodeSpec(
        type=node_type,
        label=flow.label or node_type,
        family=node_type.split(".", 1)[0],
        icon=look.icon if look else "",
        inputs=inputs,
        outputs=outputs,
        params=params,
        shelf=look.shelf if look else None,
        aliases=list(look.aliases) if look else [],
        doc_fr=flow.description or (core.doc_fr if core else ""),
        doc_en=core.doc_en if core else flow.description,
        destructive=core.destructive if core else None,
        effect=effect,
        session=core.session if core else None,
        live_only=core.live_only if core else False,
        licence=core.licence if core else None,
        source="flux" if entry.scope == "shipped" else "team",
        file=entry.path.name,
        func=body,
        simulate=simulate if effect else None,
        built_from=tuple(node.type for _, node in iter_nodes(flow)),
    )
    spec.subflow = {
        "name": entry.name,
        "scope": entry.scope,
        "locked": entry.scope == "shipped",
        "shipped": entry.scope == "shipped" or entry.shipped_path is not None,
    }
    return spec


def _body(entry: DccFlow) -> Callable[[NodeContext, Values, Values], Awaitable[Values]]:
    """Run the flow of *entry*, its interface fed by the node's params then its linked inputs."""
    interface_ids = {item.id for item in entry.flow.interface.inputs}

    async def body(ctx: NodeContext, inputs: Values, params: Values) -> Values:
        values: dict[str, Value] = {}
        for name, value in params.items():
            if name in interface_ids:
                values[name] = value
        for name, value in inputs.items():
            if name != "exec" and value is not None:
                values[name] = value
        return await ctx.call_flow(entry.name, "current", values, flow=entry.flow)

    return body


def _interface_port(item: InterfaceInput, required: bool, core_port: Port | None) -> Port:
    """A node port from an interface item.

    *core_port* (same name on the core leaf) gives its doc, menu labels and reserved options; the YAML item
    keeps its order and default.
    """
    doc_fr = doc_en = item.label or item.id
    if core_port is not None and core_port.doc_fr:
        doc_fr, doc_en = core_port.doc_fr, core_port.doc_en or core_port.doc_fr
    if item.type != "select":
        return port(item.id, item.type, doc_fr, doc_en, item.default, default=item.default, required=required)

    options = list(item.options or [])
    labels: dict[str, tuple[str, str]] = {}
    reserved: list[str] = []
    if core_port is not None:
        for value, label_fr, label_en in core_port.choice_labels:
            if value in options:
                labels[value] = (label_fr, label_en)
        reserved = [value for value in core_port.reserved if value in options]
    return port(
        item.id,
        "str",
        doc_fr,
        doc_en,
        item.default,
        default=item.default,
        choices=options,
        wirable=False,
        labels=labels,
        reserved=reserved,
    )


def _inner_look(flow: Flow) -> NodeSpec | None:
    """The first internal core node of the flow, else its last effect node (the publish in a publish flow)."""
    cores = _core_specs(flow.nodes.values())
    for spec in cores:
        if spec.internal:
            return spec
    for spec in reversed(cores):
        if spec.effect:
            return spec
    return None


def _has_effect(flow: Flow) -> bool:
    return any(spec.effect for spec in _core_specs(flow.nodes.values()))


def _core_specs(nodes: Iterable[Node]) -> list[NodeSpec]:
    found: list[NodeSpec] = []
    for node in nodes:
        spec = registry.get_core(node.type)
        if spec is not None:
            found.append(spec)
    return found


def _files() -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    shipped = shipped_dcc_dir()
    if shipped.is_dir():
        for path in sorted(shipped.glob(f"*/*{SUFFIX}")):
            found.append(("shipped", path))
    team = _team_dir()
    if team is not None and team.is_dir():
        for path in sorted(team.glob(f"*{SUFFIX}")):
            found.append(("team", path))
    return found


def _team_dir() -> Path | None:
    try:
        return locations.scope_dir("team")
    except (RuntimeError, ValueError):
        return None


def _signature(files: list[tuple[str, Path]]) -> Signature:
    found: list[tuple[str, str, int, int]] = []
    for scope, path in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        found.append((scope, str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(found)


def _read(files: list[tuple[str, Path]]) -> dict[str, DccFlow]:
    """Parse the files, shipped ones first; a broken file is skipped."""
    found: dict[str, DccFlow] = {}
    shipped_by_type: dict[str, Path] = {}
    for scope, path in files:
        try:
            text = path.read_text(encoding="utf-8")
            # A plain team flow is not a node: not worth parsing.
            if scope == "team" and "node_type:" not in text:
                continue
            flow = load_flow_text(text)
        except (OSError, FlowSchemaError, ValueError):
            continue
        if not flow.node_type:
            continue
        if scope == "shipped":
            shipped_by_type[flow.node_type] = path
            found.setdefault(flow.node_type, DccFlow(flow.name, scope, path, flow))
        else:
            found[flow.node_type] = DccFlow(flow.name, scope, path, flow, shipped_by_type.get(flow.node_type))
    return found
