"""The Flow v2 YAML schema (01_ARCHITECTURE §2, ADR 0057 / 0058).

Design choices:
  * Strict pydantic schema (``extra="forbid"``): a typo fails loudly with the
    field path, as in flux_core/loader.py.
  * ``scope``, ``version`` and ``active`` are written by the store for humans
    reading the file, and IGNORED on read: the folder and state.json are the truth.
  * The model checks the shape of a flow, not its meaning. Unknown node types,
    dangling or incompatible links are accepted here and reported by the
    validation (P4) so a file the editor saved always reloads (ADR 0058, 5).
  * Our own emitter (like catalog.render_action_yaml): stable key order, flow
    style for small records, no anchors or tags, round-trips through safe_load.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from flux_flows.core.types import is_valid_type

FORMAT_VERSION = 2
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
FIELD_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
NODE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
NODE_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
PORT_REF_RE = re.compile(r"^([a-z][a-z0-9_]{0,30})\.([a-z][a-z0-9_]*)$")

# Static routes of /flows: a flow cannot take one of these names.
RESERVED_NAMES = frozenset(
    ["catalog", "runs", "host", "nodes", "pages", "validate", "migrate", "preview", "events", "ws", "rights", "bridges"]
)
# Flow variable / interface ids that would shadow $FLUX or a context key.
RESERVED_VARS = frozenset(["flux", "project", "asset", "shot", "seq", "user", "date", "time"])
# dict (P8 n°4): the Publisher form options of publish_<soft>; no page widget (pages.KIND_FOR_TYPE).
INTERFACE_TYPES = frozenset(["bool", "int", "float", "str", "path", "dir", "pattern", "list[str]", "select", "dict"])
# P6a: a DCC node shipped as a locked subflow (node_type) takes a session and DCC nodes
# from its caller; these inputs are linked, never typed in a page form.
LINK_ONLY_TYPES = frozenset({"dcc_node", "list[dcc_node]", "publish"})
SESSION_TYPE_RE = re.compile(r"^session\[([a-z][a-z0-9_]*|\*)\]$")


def interface_type_ok(kind: str) -> bool:
    """True when a flow interface may declare an input of this type."""
    return kind in INTERFACE_TYPES or kind in LINK_ONLY_TYPES or bool(SESSION_TYPE_RE.match(kind))


SUBNET_TYPE = "subnet"

MAX_BYTES = 1024 * 1024
MAX_NODES = 500
LABEL_MAX = 80


class FlowSchemaError(ValueError):
    """The text or document is not a valid Flow v2. The message names the field."""


# -- schema -------------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Origin(_Strict):
    # Migrated v1 action (01 §15): what the v2 format has no place for is kept here.
    kind: Literal["v1"]
    name: str
    shelf: str | None = None
    thumbnail: str | None = None
    extends: str | None = None
    params: dict[str, dict[str, Any]] = {}  # "<node>.<param>" -> {label, tooltip, hide, prompt, ask_user}


# The classes below are the file format: their fields are documented in 01_ARCHITECTURE §2.


class InterfaceInput(_Strict):
    id: str
    type: str
    label: str = ""
    default: Any = None
    options: list[Any] | None = None

    @model_validator(mode="after")
    def _check(self) -> InterfaceInput:
        if not interface_type_ok(self.type):
            raise ValueError(
                f"type '{self.type}' inconnu (attendu : {', '.join(sorted(INTERFACE_TYPES))}, "
                "ou session[<logiciel>], dcc_node, publish pour un node DCC)"
            )
        if (self.options is not None) != (self.type == "select"):
            raise ValueError("'options' va avec le type select, et seulement lui")
        return self


class InterfaceOutput(_Strict):
    id: str
    type: str
    label: str = ""


class Interface(_Strict):
    inputs: list[InterfaceInput] = []
    outputs: list[InterfaceOutput] = []


class Variable(_Strict):
    name: str
    type: str
    default: Any = None


class Link(_Strict):
    from_: str = Field(alias="from")
    to: str

    @field_validator("from_", "to")
    @classmethod
    def _port_ref(cls, value: str) -> str:
        if not PORT_REF_RE.match(value):
            raise ValueError(f"'{value}' n'est pas de la forme <node>.<port>")
        return value


class Node(_Strict):
    type: str
    pos: tuple[float, float] = (0, 0)
    params: dict[str, Any] = {}
    label: str | None = None
    bypass: bool = False
    # Only on a subnet: its inner network, stored in the same file.
    nodes: dict[str, Node] | None = None
    links: list[Link] | None = None

    @model_validator(mode="after")
    def _check(self) -> Node:
        if self.type != SUBNET_TYPE and not NODE_TYPE_RE.match(self.type):
            raise ValueError(f"type '{self.type}' : attendu <famille>.<nom> ou {SUBNET_TYPE}")
        if self.type != SUBNET_TYPE and (self.nodes is not None or self.links is not None):
            raise ValueError("'nodes' et 'links' sont reserves au node subnet")
        if self.type == SUBNET_TYPE:
            self.nodes = self.nodes or {}
            self.links = self.links or []
            _check_node_ids(self.nodes)
        return self


class Group(_Strict):
    id: str
    label: str = ""
    nodes: list[str] = []
    color: str | None = None


class Note(_Strict):
    id: str
    pos: tuple[float, float] = (0, 0)
    text: str = ""


class Flow(_Strict):
    flux_flow: int
    name: str
    label: str = ""
    description: str = ""
    # Derived, written by the store, ignored on read (parse_flow resets them).
    scope: str | None = None
    version: int | None = None
    active: bool | None = None
    run_policy: Literal["skip_if_running", "queue"] = "skip_if_running"
    origin: Origin | None = None
    node_type: str | None = None
    interface: Interface = Interface()
    variables: list[Variable] = []
    nodes: dict[str, Node] = {}
    links: list[Link] = []
    groups: list[Group] = []
    notes: list[Note] = []

    @field_validator("flux_flow")
    @classmethod
    def _format(cls, value: int) -> int:
        if value != FORMAT_VERSION:
            raise ValueError(f"format {value} non pris en charge (attendu {FORMAT_VERSION})")
        return value

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not NAME_RE.match(value):
            raise ValueError("nom invalide : minuscules, chiffres et _, 2 a 41 caracteres, commence par une lettre")
        if value in RESERVED_NAMES:
            raise ValueError(f"le nom '{value}' est reserve")
        return value

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        if len(value) > LABEL_MAX:
            raise ValueError(f"libelle trop long (max {LABEL_MAX} caracteres)")
        return value

    @field_validator("node_type")
    @classmethod
    def _node_type(cls, value: str | None) -> str | None:
        if value is not None and not NODE_TYPE_RE.match(value):
            raise ValueError(f"node_type '{value}' : attendu <famille>.<nom>")
        return value

    @field_validator("interface", mode="before")
    @classmethod
    def _interface_list(cls, value: object) -> object:
        # The list form is the inputs-only shorthand.
        return {"inputs": cast("list[object]", value)} if isinstance(value, list) else value

    @model_validator(mode="after")
    def _check(self) -> Flow:
        seen: set[str] = set()
        named = [(i.id, "interface") for i in self.interface.inputs]
        named += [(v.name, "variables") for v in self.variables]
        for ident, where in named:
            if not FIELD_ID_RE.match(ident):
                raise ValueError(f"{where} : id '{ident}' invalide")
            if ident.lower() in RESERVED_VARS:
                raise ValueError(f"{where} : '{ident}' est reserve (FLUX et cles de contexte)")
            if ident in seen:
                raise ValueError(f"{where} : '{ident}' est deja declare (interface et variables partagent les noms)")
            seen.add(ident)
        outs = [o.id for o in self.interface.outputs]
        if len(set(outs)) != len(outs) or any(not FIELD_ID_RE.match(o) for o in outs):
            raise ValueError("interface.outputs : ids invalides ou en double")
        for where, typed in (("variables", self.variables), ("interface.outputs", self.interface.outputs)):
            for item in typed:
                if item.type == "exec" or not is_valid_type(item.type):
                    raise ValueError(f"{where} : type '{item.type}' invalide")
        _check_node_ids(self.nodes)
        count = sum(1 for _ in iter_nodes(self))
        if count > MAX_NODES:
            raise ValueError(f"{count} nodes : maximum {MAX_NODES}")
        return self


def _check_node_ids(nodes: dict[str, Node]) -> None:
    for node_id in nodes:
        if not NODE_ID_RE.match(node_id):
            raise ValueError(f"id de node '{node_id}' invalide")


Node.model_rebuild()


# -- read ---------------------------------------------------------------------


def _format_error(exc: ValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        fields: list[str] = []
        for part in err.get("loc", ()):
            if part != "from_":
                fields.append(str(part))
        where = ".".join(fields) or "flow"
        msg = str(err.get("msg", "")).removeprefix("Value error, ")
        parts.append(f"{where} : {msg}")
    return " ; ".join(parts)


def parse_flow(data: object) -> Flow:
    """Validate a decoded document. ``scope``, ``version``, ``active`` are dropped."""
    if not isinstance(data, dict):
        raise FlowSchemaError("un flow est un document YAML de type map")
    if "flux_flow" not in data and "steps" in data:
        raise FlowSchemaError("action v1, voir la migration")
    try:
        flow = Flow.model_validate(data)
    except ValidationError as exc:
        raise FlowSchemaError(_format_error(exc)) from None
    flow.scope = flow.version = flow.active = None
    # Links are an unordered set: keep them sorted so equal flows compare equal.
    flow.links = _sorted_links(flow.links)
    for _, node in iter_nodes(flow):
        if node.links:
            node.links = _sorted_links(node.links)
    return flow


def _sorted_links(links: list[Link]) -> list[Link]:
    return sorted(links, key=lambda link: (link.from_, link.to))


def load_flow_text(text: str) -> Flow:
    """Parse a ``.flow.yml`` text (max 1 MB)."""
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise FlowSchemaError(f"fichier trop gros (max {MAX_BYTES // 1024} Ko)")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise FlowSchemaError(f"YAML illisible : {exc}") from None
    return parse_flow(data)


def iter_nodes(flow: Flow) -> Iterator[tuple[str, Node]]:
    """All nodes, subnet contents included (ids are only unique per level)."""
    stack: list[dict[str, Node]] = [flow.nodes]
    while stack:
        for node_id, node in stack.pop().items():
            yield node_id, node
            if node.nodes:
                stack.append(node.nodes)


def v1_limit_issues(flow: Flow) -> list[dict[str, str]]:
    """Values the schema stores for V2 but V1 refuses (01 §2 "Reserve V2").

    An Instance in ``farm`` mode is an error: the mode was removed, Dispatcher nodes replace it.
    Consumed by the validation (P4).
    """
    issues: list[dict[str, str]] = []
    for node_id, node in iter_nodes(flow):
        if node.type.startswith("session.") and node.type.endswith("_instance") and node.params.get("mode") == "farm":
            issues.append(
                {
                    "code": "E_PARAM_INVALID",
                    "node": node_id,
                    "message": "le mode farm n'existe plus : utilise les nodes Dispatcher (Submit, RenderShot)",
                }
            )
    return issues


# -- emit ---------------------------------------------------------------------

_YAML_WORDS = frozenset(["true", "false", "yes", "no", "on", "off", "null", "y", "n", "~"])
_BARE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.]*$")


def scalar(value: object) -> str:
    """One YAML value on one line, quoted only when YAML would read it as something else."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return {"nan": ".nan", "inf": ".inf", "-inf": "-.inf"}[repr(value)]
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        text = repr(value)
        # PyYAML (YAML 1.1) reads 1e+20 as a string: it needs the dot.
        return text if "." in text or "e" not in text else text.replace("e", ".0e", 1)
    text = str(value)
    if _BARE_RE.match(text) and text.lower() not in _YAML_WORDS:
        return text
    return json.dumps(text, ensure_ascii=False)


def flow_style(value: object) -> str:
    """A value written the short YAML way: ``{key: value}`` and ``[a, b]``, on one line."""
    if isinstance(value, dict):
        entries: list[str] = []
        for key, item in cast("dict[object, object]", value).items():
            entries.append(f"{scalar(key)}: {flow_style(item)}")
        return "{" + ", ".join(entries) + "}"
    if isinstance(value, list | tuple):
        return "[" + ", ".join(flow_style(v) for v in cast("list[object]", value)) + "]"
    return scalar(value)


def _drop_none(doc: dict[str, Any], keep: tuple[str, ...] = ()) -> dict[str, Any]:
    kept: dict[str, Any] = {}
    for key, value in doc.items():
        if value is not None or key in keep:
            kept[key] = value
    return kept


def _node_doc(node: Node) -> dict[str, Any]:
    doc: dict[str, Any] = {"type": node.type, "pos": list(node.pos), "params": node.params}
    if node.label is not None:
        doc["label"] = node.label
    if node.bypass:
        doc["bypass"] = True
    return doc


def _link_docs(links: list[Link]) -> list[dict[str, str]]:
    return [{"from": link.from_, "to": link.to} for link in _sorted_links(links)]


def _emit_network(out: list[str], nodes: dict[str, Node], links: list[Link], indent: int) -> None:
    pad = " " * indent
    out.append(f"{pad}nodes:" + ("" if nodes else " {}"))
    for node_id, node in nodes.items():
        if node.type != SUBNET_TYPE:
            out.append(f"{pad}  {node_id}: {flow_style(_node_doc(node))}")
            continue
        out.append(f"{pad}  {node_id}:")
        for key, value in _node_doc(node).items():
            out.append(f"{pad}    {key}: {flow_style(value)}")
        _emit_network(out, node.nodes or {}, node.links or [], indent + 4)
    out.append(f"{pad}links:" + ("" if links else " []"))
    out += [f"{pad}  - {flow_style(link)}" for link in _link_docs(links)]


def dump_flow(flow: Flow, *, scope: str | None = None, version: int | None = None, active: bool | None = None) -> str:
    """Stable YAML text. Without the derived fields it is the canonical content
    used to decide whether an increment changes anything."""
    out = [f"flux_flow: {FORMAT_VERSION}", f"name: {flow.name}"]
    if flow.label:
        out.append(f"label: {scalar(flow.label)}")
    if flow.description:
        out.append(f"description: {scalar(flow.description)}")
    for key, value in (("scope", scope), ("version", version), ("active", active)):
        if value is not None:
            out.append(f"{key}: {scalar(value)}")
    out.append(f"run_policy: {flow.run_policy}")
    if flow.origin:
        origin: dict[str, object] = {}
        for key, value in flow.origin.model_dump().items():
            if value not in (None, {}):
                origin[key] = value
        out.append(f"origin: {flow_style(origin)}")
    if flow.node_type:
        out.append(f"node_type: {flow.node_type}")
    inputs: list[dict[str, Any]] = []
    for declared in flow.interface.inputs:
        inputs.append(_drop_none(declared.model_dump(), keep=("default",)))
    if flow.interface.outputs:
        out += ["interface:", "  inputs:"] if inputs else ["interface:", "  inputs: []"]
        out += [f"    - {flow_style(i)}" for i in inputs]
        out.append("  outputs:")
        for output in flow.interface.outputs:
            out.append(f"    - {flow_style(output.model_dump())}")
    elif inputs:
        out.append("interface:")
        out += [f"  - {flow_style(i)}" for i in inputs]
    if flow.variables:
        out.append("variables:")
        for variable in flow.variables:
            out.append(f"  - {flow_style(_drop_none(variable.model_dump()))}")
    _emit_network(out, flow.nodes, flow.links, 0)
    if flow.groups:
        out.append("groups:")
        for group in flow.groups:
            out.append(f"  - {flow_style(_drop_none(group.model_dump()))}")
    if flow.notes:
        out.append("notes:")
        for note in flow.notes:
            out.append(f"  - {flow_style({'id': note.id, 'pos': list(note.pos), 'text': note.text})}")
    return "\n".join(out) + "\n"


def to_document(flow: Flow) -> dict[str, Any]:
    """JSON-ready document for the API (same keys as the YAML)."""
    return yaml.safe_load(dump_flow(flow))
