"""What every check of a flow shares: the issue, the environment and the graph read once."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, cast

from flux_flows.core.model import (
    SUBNET_TYPE,
    Flow,
    Link,
    Node,
)
from flux_flows.core.ports import plugged_ports
from flux_flows.nodes import registry
from flux_flows.nodes.data import VALUE_TYPES
from flux_flows.nodes.registry import NodeSpec, Port

ERROR, WARNING = "error", "warning"
MIN_EVERY_S = 5  # hard minimum of a scan (01 §8, E_PARAM_INVALID below)
FAST_EVERY_S = 10  # W_SCAN_TOO_FAST below
MIN_SCENE_EVERY_S = 2  # event.scene_opened polls a local DCC
SCHEDULE, SCENE_OPENED = "event.schedule", "event.scene_opened"
MAX_SUBFLOW_DEPTH = 8

FOREACH_BEGIN, FOREACH_END = "operator.foreach_begin", "operator.foreach_end"
FOR_BEGIN, FOR_END = "operator.for_begin", "operator.for_end"
WHILE_BEGIN, WHILE_END = "operator.while_begin", "operator.while_end"
BLOCKS = {FOREACH_BEGIN: FOREACH_END, FOR_BEGIN: FOR_END, WHILE_BEGIN: WHILE_END}
ENDS = {end: begin for begin, end in BLOCKS.items()}
FLOW_CALL = "subflow.flow_call"
LEGACY = "flux.legacy_command"
PAGE_NODE = "event.page_inputs"
DYNAMIC = (FLOW_CALL, LEGACY, PAGE_NODE)  # ports declared in params.ports (+ any name for FlowCall)
LOOP_RISKY = ("action.delete", "action.move")
_LIST_RE = re.compile(r"^list\[(.+)\]$")
_PASS = {  # (type, output) -> input whose type the output takes
    ("operator.null", "value"): "value",
    ("logic.select", "value"): "a",
    ("operator.list_filter", "items"): "list",
    ("operator.list_filter", "rejected"): "list",
    ("operator.list_sort", "items"): "list",
    ("operator.list_unique", "items"): "list",
    ("operator.list_append", "items"): "list",
}


@dataclass
class Issue:
    """One problem of a flow, shown by the editor in French or English."""

    level: str
    code: str
    node: str | None
    port: str | None
    message_fr: str
    message_en: str
    why_fr: str = ""
    why_en: str = ""
    fix: dict[str, Any] | None = None
    link: dict[str, str] | None = None  # the faulty link, when there is one (marked in the editor)

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "node": self.node,
            "port": self.port,
            "message_fr": self.message_fr,
            "message_en": self.message_en,
            "why_fr": self.why_fr,
            "why_en": self.why_en,
            "fix": self.fix,
            "link": self.link,
        }


@dataclass
class Env:
    """What the validation needs beyond the document. Every field is optional."""

    project: str | None = None  # project of the flow (scope project)
    flux_root: str | None = None
    projects_dir: str | None = None
    flow_loader: Callable[[str], Flow | None] | None = None  # name -> Flow (FlowCall cycles)
    tested: Iterable[str] | None = None  # node ids the dry run of this version simulated
    shipped_changed: bool = False  # team copy older than the shipped flow
    page_links: list[dict[str, Any]] | None = None  # links of the TOOL pages to this flow (P7, page_links)
    page_lookup: Callable[[str], Any] | None = None  # page id -> Page or None (Page node)


def default_env(project: str | None = None, **extra: Any) -> Env:  # noqa: ANN401 - any field of Env
    """Env with this machine's FLUX_ROOT and projects folder (None without config)."""
    root = projects = None
    folders = plugged_ports().folders
    try:
        found = folders.root()
        if found:
            root, projects = str(found), str(folders.projects_dir())
    except Exception:  # noqa: BLE001 - no config (tests, first launch)
        root = projects = None
    return Env(project=project, flux_root=root, projects_dir=projects, **extra)


# -- messages -----------------------------------------------------------------

_WHY = {
    "E_SCHEMA": ("format strict : le fichier doit se relire tel quel", "strict format: the file must reload as is"),
    "E_UNKNOWN_NODE": ("rien ne peut tourner", "nothing can run"),
    "E_PARAM_INVALID": ("valeur inexecutable", "the value cannot run"),
    "E_LINK_INVALID": ("ordre ou valeur ambigus", "ambiguous order or value"),
    "E_TYPE_MISMATCH": ("pas de conversion sourde", "no silent conversion"),
    "E_REQUIRED_EMPTY": ("le node echouerait", "the node would fail"),
    "E_NO_EVENT": ("rien ne le declenche", "nothing triggers it"),
    "E_EXEC_CYCLE": ("boucle infinie", "endless loop"),
    "E_BLOCK_UNBALANCED": ("corps de boucle non delimite", "loop body not delimited"),
    "E_NO_SESSION": ("rien a qui parler", "nothing to talk to"),
    "E_LIVE_ONLY": ("pas d'interface en headless", "no interface in headless"),
    "E_VAR_NEVER_SET": ("valeur indefinie", "undefined value"),
    "E_DATA_BEFORE_PRODUCED": ("valeur absente", "missing value"),
    "E_UNKNOWN_TOKEN": ("resultat vide", "empty result"),
    "E_SUBFLOW_CYCLE": ("recursion infinie", "endless recursion"),
    "E_DESTRUCTIVE_UNCONFIRMED": (
        "l'API ne contourne pas la validation au curseur",
        "the API does not bypass the slide to confirm",
    ),
    "W_DESTRUCTIVE_UNTESTED": ("effet irreversible", "irreversible effect"),
    "W_DESTRUCTIVE_IN_LOOP": ("multiplie l'effet", "multiplies the effect"),
    "W_ABSOLUTE_PATH": ("echoue sur un autre poste", "fails on another computer"),
    "W_OTHER_PROJECT": ("effet hors perimetre", "effect out of scope"),
    "W_SCAN_TOO_FAST": ("charge reseau (ADR 0056)", "network load (ADR 0056)"),
    "W_WHILE_NO_EXIT": ("boucle jusqu'au plafond", "loops up to the ceiling"),
    "W_ISOLATED_NODE": ("aucun effet", "no effect"),
    "W_LICENCE": ("ADR 0007 : FLUX ne prend aucune licence lui-meme", "ADR 0007: FLUX itself takes no licence"),
    "W_SHIPPED_CHANGED": ("reprise de l'ADR 0039", "from ADR 0039"),
    "W_PORT_HIDDEN": ("valeur ignoree dans ce mode", "value ignored in this mode"),
    "W_PAGE_LINK_BROKEN": ("la page n'est pas ouverte a ce moment-la", "the page is not open at that moment"),
    "E_PAGE_NOT_FOUND": ("aucun clic ne peut lancer ce flow", "no click can start this flow"),
}


def new_issue(
    code: str,
    node: str | None,
    fr: str,
    en: str,
    *,
    port: str | None = None,
    fix: dict[str, Any] | None = None,
    link: Link | None = None,
) -> Issue:
    why_fr, why_en = _WHY[code]
    return Issue(
        ERROR if code.startswith("E_") else WARNING,
        code,
        node,
        port,
        fr,
        en,
        why_fr,
        why_en,
        fix,
        {"from": link.from_, "to": link.to} if link is not None else None,
    )


def new_fix(kind: str, **args: object) -> dict[str, Any]:
    return {"kind": kind, "args": args}


def split(ref: str) -> tuple[str, str]:
    node, _, port = ref.partition(".")
    return node, port


# -- one network ----------------------------------------------------------------


class Net:
    """One network (the flow, or the inside of a subnet) with its ports resolved."""

    def __init__(self, flow: Flow, nodes: dict[str, Node], links: list[Link]) -> None:
        self.flow, self.nodes, self.links = flow, nodes, links
        self.specs: dict[str, NodeSpec | None] = {}
        for nid, node in nodes.items():
            self.specs[nid] = spec_of(node)
        self.var_types = {v.name: v.type for v in flow.variables}
        self.iface_types = {i.id: i.type for i in flow.interface.inputs}
        self.data_in: dict[tuple[str, str], Link] = {}
        self.exec_out: dict[tuple[str, str], str] = {}
        self.exec_preds: dict[str, set[str]] = {nid: set() for nid in nodes}
        self.exec_succ: dict[str, list[tuple[str, str]]] = {nid: [] for nid in nodes}
        self.data_succ: dict[str, set[str]] = {nid: set() for nid in nodes}
        self.linked: set[str] = set()
        self.good_links: list[Link] = []

    def name(self, nid: str) -> str:
        node, spec = self.nodes.get(nid), self.specs.get(nid)
        label = (
            (node.label if node and node.label else None)
            or (spec.label if spec else None)
            or (node.type if node else "?")
        )
        return f"{label} {nid}"

    def inputs(self, nid: str) -> dict[str, Port]:
        spec, node = self.specs.get(nid), self.nodes[nid]
        if spec is None:
            return {}
        out = {p.name: p for p in spec.params}  # every param is promotable to an input (02 §1)
        out.update({p.name: p for p in spec.inputs})
        if node.type in DYNAMIC:
            for pname, ptype in _declared_ports(node, "inputs").items():
                out.setdefault(pname, Port(pname, str(ptype)))
        return out

    def outputs(self, nid: str) -> dict[str, str]:
        spec, node = self.specs.get(nid), self.nodes[nid]
        if spec is None:
            return {}
        out = {p.name: p.type for p in spec.outputs}
        if node.type in DYNAMIC:
            for pname, ptype in _declared_ports(node, "outputs").items():
                out.setdefault(pname, str(ptype))
        return out

    def is_event(self, nid: str) -> bool:
        return self.nodes[nid].type.startswith("event.")

    def runs_in_chain(self, nid: str) -> bool:
        """Executed by the exec cursor (event, exec node, linked exec? reader); else pure."""
        if self.is_event(nid):
            return True
        port = self.inputs(nid).get("exec")
        if port is None or port.type != "exec":
            return False
        return port.required or bool(self.exec_preds.get(nid))

    # -- types --

    def in_type(self, nid: str, port: str, depth: int) -> str | None:
        link = self.data_in.get((nid, port))
        if link is None:
            return None
        src, sport = split(link.from_)
        return self.out_type(src, sport, depth + 1)

    def out_type(self, nid: str, port: str, depth: int = 0) -> str:
        declared = self.outputs(nid).get(port, "any")
        if "any" not in declared or depth > 30:
            return declared
        node = self.nodes[nid]
        kind, params = node.type, node.params
        if kind == "data.value" and port == "value":
            typed = str(params.get("type") or "str")
            return "list[any]" if typed == "list" else (typed if typed in VALUE_TYPES else declared)
        if kind in ("data.get_variable", "data.set_variable") and port == "value":
            return self.var_types.get(str(params.get("name") or ""), declared)
        if kind == "data.flow_input" and port == "value":
            found = self.iface_types.get(str(params.get("id") or ""))
            return "str" if found == "select" else (found or declared)
        if kind == FOREACH_BEGIN and port == "item":
            inner = _LIST_RE.match(self.in_type(nid, "list", depth) or "")
            return inner.group(1) if inner else declared
        if kind == FOREACH_END and port == "results":
            got = self.in_type(nid, "collect", depth)
            return f"list[{got}]" if got and got != "exec" else declared
        if kind == "operator.list_get" and port == "item":
            inner = _LIST_RE.match(self.in_type(nid, "list", depth) or "")
            return inner.group(1) if inner else declared
        source = _PASS.get((kind, port))
        if source:
            return self.in_type(nid, source, depth) or declared
        return declared


def spec_of(node: Node) -> NodeSpec | None:
    """What the catalog knows of a node: None for a subnet or an unknown type."""
    return None if node.type == SUBNET_TYPE else registry.get_node(node.type)


def _declared_ports(node: Node, side: str) -> dict[str, Any]:
    """The ports a dynamic node declares in params.ports, on its "inputs" or "outputs" side."""
    ports: dict[str, Any] = node.params.get("ports") or {}
    return ports.get(side) or {}


def title(flow: Flow, nid: str) -> str:
    """Label of a node the catalog knows."""
    node = flow.nodes[nid]
    return node.label or cast("NodeSpec", registry.get_node(node.type)).label
