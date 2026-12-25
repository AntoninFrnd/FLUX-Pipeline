"""The @flow_node registry (01_ARCHITECTURE §1, 02_NODES §1).

A node type is "<family>.<name>" with documented ports (doc_fr / doc_en /
example), a Shelf rank and Tab-search aliases. FLUX's own node types live in
one module per family (BUILTIN_MODULES, imported by ensure_builtin); a brick ships
its node pack in its own package and the host names the active packs (use_packs,
ADR 0100 point 2); team nodes come from config/extensions/nodes/*.py. The loader
only imports a file that contains "@flow_node": the v1 config/nodes files copied
there stay inert (they belong to flux_core).

Team nodes run with FLUX's own rights (gap to ADR 0014, assumed by ADR 0057).

Body contract (nodes/contract.py): ``func(ctx, inputs, params) -> outputs``; a
node with an effect (``effect=True`` or destructive) must give ``simulate``
with the same signature returning ``{lines, outputs}`` (dry run, 01 §5).
"""

from __future__ import annotations

import importlib.util
import sys
import threading
from collections.abc import Callable, Iterable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from importlib.abc import Loader
from importlib.machinery import ModuleSpec
from pathlib import Path
from typing import Any, cast

from flux_runtime.logs import get_logger

from flux_flows.core.model import NODE_TYPE_RE, SUBNET_TYPE
from flux_flows.core.types import catalog_types, is_valid_type
from flux_flows.nodes.contract import Value, Values

FAMILIES: tuple[str, ...] = (
    "event",
    "data",
    "logic",
    "operator",
    "action",
    "flux",
    "session",
    "dcc",
    "bridge",
    "dispatcher",
    "subflow",
)
MARKER = "@flow_node"
BUILTIN_MODULES: tuple[str, ...] = (
    "flux_flows.nodes.event",
    "flux_flows.nodes.data",
    "flux_flows.nodes.logic",
    "flux_flows.nodes.operator",
    "flux_flows.nodes.action",
    "flux_flows.nodes.subflow",
    "flux_flows.nodes.bridge",
    "flux_flows.nodes.dcc_houdini",
    "flux_flows.nodes.dcc_maya",
    "flux_flows.nodes.headless",
    "flux_flows.nodes.dcc_softs",
    "flux_flows.nodes.dcc_nuke",
    "flux_flows.nodes.dcc_substance",
    "flux_flows.nodes.dcc_marvelous",
    "flux_flows.nodes.dcc_zbrush",
    "flux_flows.nodes.dcc_mari",
    "flux_flows.nodes.page_nodes",
    "flux_flows.nodes.dcc_extension",
)
_TEAM_MODULE_PREFIX = "flux_flows_team_nodes."


class NodeDefinitionError(ValueError):
    """A @flow_node declaration is wrong. The message names the node type."""


@dataclass(frozen=True)
class Port:
    name: str
    type: str
    doc_fr: str = ""
    doc_en: str = ""
    example: Any = None
    required: bool = False
    default: Any = None
    # Editor hints (params): the allowed values of a choice param, in menu order;
    # wirable=False = a constant (never promoted to an input, no link into it);
    # tokens = a project token section (type, name, step, seq, shot...) offered in a menu.
    # R1: choice_labels = ((value, label_fr, label_en), ...) readable menu entries;
    # reserved = choices shown in the menu but disabled (e.g. instance mode farm, V2).
    choices: tuple[Any, ...] | None = None
    wirable: bool = True
    tokens: str | None = None
    choice_labels: tuple[tuple[Any, str, str], ...] = ()
    reserved: tuple[Any, ...] = ()
    # R1 retake 2: when = (param, values): the port is shown (node, Params) only while that
    # param (or its default) is one of the values; a link into a hidden port is W_PORT_HIDDEN.
    when: tuple[str, tuple[Any, ...]] | None = None

    def to_dict(self) -> dict[str, Any]:
        labels: dict[str, dict[str, str]] = {}
        for value, fr, en in self.choice_labels:
            labels[str(value)] = {"fr": fr, "en": en}
        reserved = list(map(str, self.reserved))
        when = {"param": self.when[0], "in": list(self.when[1])} if self.when else None
        return {
            "name": self.name,
            "type": self.type,
            "doc_fr": self.doc_fr,
            "doc_en": self.doc_en,
            "example": self.example,
            "required": self.required,
            "default": self.default,
            "choices": list(self.choices) if self.choices is not None else None,
            "wirable": self.wirable,
            "tokens": self.tokens,
            "choice_labels": labels or None,
            "reserved": reserved or None,
            "when": when,
        }


def port(
    name: str,
    type: str,
    doc_fr: str = "",
    doc_en: str = "",
    example: Value = None,
    required: bool = False,
    default: Value = None,
    *,
    choices: Iterable[Value] | None = None,
    wirable: bool = True,
    tokens: str | None = None,
    labels: Mapping[Any, tuple[str, str]] | None = None,
    reserved: Iterable[Value] = (),
    when: Mapping[str, Iterable[Value]] | None = None,
) -> Port:
    """A port or param. *choices* keep their declaration order in the menu; *labels* maps a
    choice to (label_fr, label_en); *reserved* choices are listed but cannot be picked."""
    if type == "exec" and not doc_fr:
        fallback_fr, fallback_en = EXEC_DOCS.get(name, EXEC_DOCS[""])
        doc_fr, doc_en = fallback_fr, doc_en or fallback_en

    choice_labels: list[tuple[Value, str, str]] = []
    for value, (fr, en) in (labels or {}).items():
        choice_labels.append((value, fr, en))

    shown_when = None
    for param, values in (when or {}).items():
        shown_when = (param, tuple(values))
        break

    menu = tuple(choices) if choices is not None else None
    return Port(
        name,
        type,
        doc_fr,
        doc_en,
        example,
        required,
        default,
        menu,
        bool(wirable),
        tokens or None,
        tuple(choice_labels),
        tuple(reserved),
        shown_when,
    )


def port_visible(spec: NodeSpec, p: Port, params: Values) -> bool:
    """Is *p* shown for these params (its ``when`` param, or that param's default)?"""
    if not p.when:
        return True
    name, values = p.when
    value = params.get(name)
    if value in (None, ""):
        value = _default_of(spec, name)
    if isinstance(value, str) and ("{" in value or "$" in value):
        return True  # templated: unknown before the run
    wanted: set[str] = set()
    for choice in values:
        wanted.add(str(choice).lower())
    return str(value).strip().lower() in wanted


@dataclass
class NodeSpec:
    type: str
    label: str
    family: str
    icon: str = ""
    inputs: list[Port] = field(default_factory=list[Port])
    outputs: list[Port] = field(default_factory=list[Port])
    params: list[Port] = field(default_factory=list[Port])
    shelf: int | None = None
    aliases: list[str] = field(default_factory=list[str])
    doc_fr: str = ""
    doc_en: str = ""
    destructive: Any = None  # True, or {"param": .., "equals": ..}
    effect: bool = False  # acts on the world: simulated in a dry run
    # DCC flags (02 §1), read by the validation (P4); the nodes using them come in P6.
    session: str | None = None  # S:<soft>: the "session" input must be linked (E_NO_SESSION)
    live_only: bool = False  # L: refused on a headless session (E_LIVE_ONLY)
    licence: Any = None  # $: True, or {"param": .., "equals": ..} like destructive (W_LICENCE)
    raw: tuple[str, ...] = ()  # params the engine does not resolve ({token}, $FLUX, ${var})
    source: str = "flux"  # flux | team
    file: str = ""
    func: Callable[..., Any] | None = None
    simulate: Callable[..., Any] | None = None
    # P6a: internal = the core leaf of a DCC subflow node, hidden from Tab / Shelf;
    # subflow = {name, scope, locked, shipped} of a node shipped as a locked subflow (dcc_nodes.py).
    internal: bool = False
    subflow: dict[str, Any] | None = None
    built_from: tuple[str, ...] = ()  # node types of that flow, subnets included

    def to_dict(self) -> dict[str, Any]:
        inputs: list[dict[str, Any]] = []
        for p in self.inputs:
            inputs.append(p.to_dict())
        outputs: list[dict[str, Any]] = []
        for p in self.outputs:
            outputs.append(p.to_dict())
        params: list[dict[str, Any]] = []
        for p in self.params:
            params.append(p.to_dict())
        return {
            "type": self.type,
            "label": self.label,
            "family": self.family,
            "icon": self.icon,
            "inputs": inputs,
            "outputs": outputs,
            "params": params,
            "shelf": self.shelf,
            "aliases": list(self.aliases),
            "doc_fr": self.doc_fr,
            "doc_en": self.doc_en,
            "destructive": self.destructive,
            "effect": self.effect,
            "raw": list(self.raw),
            "source": self.source,
            "file": self.file,
            "session": self.session,
            "live_only": self.live_only,
            "licence": self.licence,
            "internal": self.internal,
            "subflow": self.subflow,
        }


def flag_on(flag: Value, spec: NodeSpec, params: Values) -> bool:
    """Is a conditional flag (destructive, licence) true for these params?

    ``{"param": p, "equals": v}`` compares the param, or its default when unset.
    """
    if not flag:
        return False
    if not isinstance(flag, dict):
        return True
    condition = cast(Values, flag)
    name = condition.get("param")
    value = params[cast(str, name)] if name in params else _default_of(spec, name)
    return value == condition.get("equals")


def _default_of(spec: NodeSpec, name: object) -> Value:
    for p in (*spec.params, *spec.inputs):
        if p.name == name:
            return p.default
    return None


_REGISTRY: dict[str, NodeSpec] = {}
_LOCK = threading.RLock()
# Set while a team file is imported, so its nodes are tagged with it.
_LOADING: dict[str, str] = {}

log = get_logger("flows.registry")

# Node packs of the installed bricks, {module name: brick}, as the host gave them (use_packs).
# A pack is imported once: after a test emptied the registry its specs are put back,
# so the wiring the host plugged into the pack module stays.
_PACKS: dict[str, str] = {}
OWN_BRICK = "flows"  # the brick of every node that is in no pack
_PACK_SPECS: dict[str, list[NodeSpec]] = {}
_PACK_ERRORS: dict[str, str] = {}


# Tooltip of an exec port declared without a doc, by its usual name.
EXEC_DOCS: dict[str, tuple[str, str]] = {
    "exec": (
        "Quand ce node s'exécute : relie la sortie then du node d'avant",
        "When this node runs: link the then output of the node before",
    ),
    "then": ("Suite du flow : le node relié ici s'exécute ensuite", "Next step: the node linked here runs next"),
    "on_error": (
        "Si ce node échoue : le node relié ici s'exécute au lieu d'arrêter le run",
        "When this node fails: the node linked here runs instead of stopping the run",
    ),
    "loop": ("Corps de la boucle : exécuté une fois par tour", "Loop body: runs once per turn"),
    "done": ("Après la boucle : exécuté une fois tous les tours finis", "After the loop: runs once every turn is done"),
    "else": ("Si la condition est fausse", "When the condition is false"),
    "default": ("Si aucun cas ne correspond", "When no case matches"),
    "": ("Ordre d'exécution : relie à un autre port d'exécution", "Execution order: link to another execution port"),
}


def flow_node(
    type: str,
    label: str,
    *,
    icon: str = "",
    inputs: Iterable[Port] = (),
    outputs: Iterable[Port] = (),
    params: Iterable[Port] = (),
    shelf: int | None = None,
    aliases: Iterable[str] = (),
    doc_fr: str = "",
    doc_en: str = "",
    destructive: Value = None,
    effect: bool = False,
    simulate: Callable[..., Any] | None = None,
    raw: Iterable[str] = (),
    session: str | None = None,
    live_only: bool = False,
    licence: Value = None,
    internal: bool = False,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare a node type. The decorated function is its body (run by the engine)."""
    if not NODE_TYPE_RE.match(type):
        raise NodeDefinitionError(f"type '{type}' : attendu <famille>.<nom>")
    family = type.split(".", 1)[0]
    if family not in FAMILIES:
        raise NodeDefinitionError(f"{type} : famille '{family}' inconnue ({', '.join(FAMILIES)})")
    effect = bool(effect or destructive)
    if effect and simulate is None:
        raise NodeDefinitionError(f"{type} : un node a effet doit définir simulate (essai à blanc)")
    spec = NodeSpec(
        type=type,
        label=label,
        family=family,
        icon=icon,
        inputs=_check_ports(type, "entree", inputs),
        outputs=_check_ports(type, "sortie", outputs),
        params=_check_ports(type, "parametre", params),
        shelf=shelf,
        aliases=list(aliases),
        doc_fr=doc_fr,
        doc_en=doc_en,
        destructive=destructive,
        effect=effect,
        simulate=simulate,
        raw=tuple(raw),
        session=session,
        live_only=bool(live_only),
        licence=licence,
        internal=bool(internal),
    )

    def decorate(func: Callable[..., Any]) -> Callable[..., Any]:
        spec.func = func
        loading = _LOADING.get("file")
        if loading:
            spec.source, spec.file = "team", loading
        with _LOCK:
            if type in _REGISTRY:
                raise NodeDefinitionError(f"{type} : déjà déclaré ({_REGISTRY[type].file or 'FLUX'})")
            _REGISTRY[type] = spec
        return func

    return decorate


def _check_ports(node_type: str, kind: str, ports: Iterable[object]) -> list[Port]:
    """A team node may hand anything over: each port is checked before it is kept."""
    checked: list[Port] = []
    names: set[str] = set()
    for p in ports:
        if not isinstance(p, Port):
            raise NodeDefinitionError(f"{node_type} : {kind} doit être déclaré avec port()")
        if p.name in names:
            raise NodeDefinitionError(f"{node_type} : {kind} '{p.name}' en double")
        if not is_valid_type(p.type):
            raise NodeDefinitionError(f"{node_type} : {kind} '{p.name}' a un type inconnu '{p.type}'")

        extra: list[Value] = list(p.reserved)
        for value, _fr, _en in p.choice_labels:
            extra.append(value)
        if extra and (p.choices is None or not _all_in(extra, p.choices)):
            raise NodeDefinitionError(f"{node_type} : {kind} '{p.name}' : libellé ou option réservée hors choices")
        names.add(p.name)
        checked.append(p)
    return checked


def _all_in(values: list[Value], choices: tuple[Value, ...]) -> bool:
    return all(value in choices for value in values)


_BUILTIN_SENTINEL = "event.manual"


def ensure_builtin() -> None:
    """Import FLUX's own node modules (they register on import). Re-imports them when a test
    emptied the registry behind our back."""
    if _BUILTIN_SENTINEL in _REGISTRY:
        return
    with _LOCK:
        if _BUILTIN_SENTINEL in _REGISTRY:
            return
        leftovers: list[str] = []
        for node_type, spec in _REGISTRY.items():
            if spec.func and spec.func.__module__ in BUILTIN_MODULES:
                leftovers.append(node_type)
        for node_type in leftovers:
            del _REGISTRY[node_type]

        for name in BUILTIN_MODULES:
            if name in sys.modules:
                importlib.reload(sys.modules[name])
            else:
                importlib.import_module(name)
        for name in _PACKS:
            _load_pack(name)


def use_packs(packs: Mapping[str, str]) -> None:
    """Name the node packs of the installed bricks, {module: brick} such as
    ``{"flux_dispatcher.flow_nodes": "dispatcher"}``; they load with FLUX's own nodes."""
    with _LOCK:
        _PACKS.clear()
        _PACKS.update(packs)
        # Builtins already loaded: load only the packs (reloading the builtins would declare
        # the nodes dcc_common builds for each soft twice). Otherwise ensure_builtin loads them.
        if _BUILTIN_SENTINEL in _REGISTRY:
            for name in _PACKS:
                _load_pack(name)


def get_core(node_type: str) -> NodeSpec | None:
    """A node registered in Python (FLUX or team), never a DCC subflow node."""
    ensure_builtin()
    with _LOCK:
        return _REGISTRY.get(node_type)


def get_node(node_type: str) -> NodeSpec | None:
    """Python nodes first, then the DCC nodes shipped as locked subflows (dcc_nodes.py)."""
    spec = get_core(node_type)
    if spec is not None:
        return spec
    from flux_flows.services import dcc_nodes  # noqa: PLC0415  <import cycle: dcc_nodes builds NodeSpec>

    return dcc_nodes.get_spec(node_type)


def all_nodes() -> list[NodeSpec]:
    from flux_flows.services import dcc_nodes  # noqa: PLC0415  <import cycle: dcc_nodes builds NodeSpec>

    ensure_builtin()
    with _LOCK:
        nodes = dict(_REGISTRY)
    for node_type, spec in dcc_nodes.specs().items():
        nodes.setdefault(node_type, spec)
    return sorted(nodes.values(), key=_shelf_order)


def missing_brick(spec: NodeSpec, inactive: AbstractSet[str]) -> str | None:
    """The brick of *inactive* that this node needs, None when it can run. A node made of a
    flow also needs the bricks of the nodes inside."""
    parts: list[NodeSpec | None] = [spec]
    for node_type in spec.built_from:
        parts.append(get_core(node_type))
    for part in parts:
        if part is None or part.func is None:
            continue
        brick = _PACKS.get(part.func.__module__, OWN_BRICK)
        if brick in inactive:
            return brick
    return None


def can_run_all(node_types: Iterable[str], inactive: AbstractSet[str]) -> bool:
    """Whether every one of these nodes is installed and belongs to no *inactive* brick."""
    for node_type in node_types:
        if node_type == SUBNET_TYPE:
            continue
        spec = get_node(node_type)
        if spec is None or missing_brick(spec, inactive):
            return False
    return True


def load_team_nodes(folder: Path | None) -> list[dict[str, str]]:
    """(Re)import the team node files of *folder* that changed, one file at a time.

    Returns ``node_errors``: one ``{file, error}`` per file that failed; the other files still
    load. A file without the "@flow_node" marker is never imported.
    """
    ensure_builtin()  # a team file can never take a FLUX node type
    files: dict[str, Path] = {}
    if folder and folder.is_dir():
        for path in sorted(folder.glob("*.py")):
            files[path.name] = path

    with _LOCK:
        for name in list(_TEAM_FILES):
            if name not in files:
                _unload_team_file(name)
        for name, path in files.items():
            _refresh_team_file(name, path)

        errors: list[dict[str, str]] = []
        for name, entry in sorted(_TEAM_FILES.items()):
            if entry.error:
                errors.append({"file": name, "error": entry.error})
        return errors


def catalog(team_folder: Path | None, inactive: AbstractSet[str] = frozenset()) -> dict[str, Any]:
    """Body of GET /flows/catalog, without the nodes of the *inactive* bricks."""
    errors = load_team_nodes(team_folder)
    for name, error in sorted(_PACK_ERRORS.items()):
        errors.append({"file": name, "error": error})
    nodes: list[dict[str, Any]] = []
    for spec in all_nodes():
        if missing_brick(spec, inactive) is None:
            nodes.append(spec.to_dict())
    return {"nodes": nodes, "families": list(FAMILIES), "types": catalog_types(), "node_errors": errors}


def _shelf_order(spec: NodeSpec) -> tuple[int, str]:
    return FAMILIES.index(spec.family), spec.type


def _load_pack(name: str) -> None:
    """Import one pack, or put back its specs. A broken pack is logged and skipped: the other
    nodes still load."""
    known = _PACK_SPECS.get(name)
    if known is not None:
        for spec in known:
            _REGISTRY.setdefault(spec.type, spec)
        return

    try:
        importlib.import_module(name)
    except Exception as exc:  # noqa: BLE001  <a broken pack must not break the catalog>
        _PACK_ERRORS[name] = f"{type(exc).__name__}: {exc}"
        log.warning("Flows node pack %s skipped: %s", name, exc)
        return

    _PACK_ERRORS.pop(name, None)
    # The host may have imported the pack first (to plug its wiring), so its nodes were
    # registered then: the module of each body says which ones are the pack's.
    specs: list[NodeSpec] = []
    for spec in _REGISTRY.values():
        if spec.func and spec.func.__module__ == name:
            specs.append(spec)
    _PACK_SPECS[name] = specs


@dataclass
class _TeamFile:
    sig: tuple[float, int]
    types: list[str]
    error: str | None = None


# Loaded team files by name: a file is re-imported only when it changed (hot reload per file).
_TEAM_FILES: dict[str, _TeamFile] = {}


def _refresh_team_file(name: str, path: Path) -> None:
    signature = _file_sig(path)
    entry = _TEAM_FILES.get(name)
    if signature is None:
        _unload_team_file(name)
        return
    if entry and entry.sig == signature and all(t in _REGISTRY for t in entry.types):
        return
    _unload_team_file(name)
    _TEAM_FILES[name] = _import_team_file(path, signature)


def _file_sig(path: Path) -> tuple[float, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime, stat.st_size


def _unload_team_file(name: str) -> None:
    entry = _TEAM_FILES.pop(name, None)
    for node_type in entry.types if entry else ():
        spec = _REGISTRY.get(node_type)
        if spec is not None and spec.source == "team" and spec.file == name:
            del _REGISTRY[node_type]
    sys.modules.pop(_TEAM_MODULE_PREFIX + Path(name).stem, None)


def _import_team_file(path: Path, sig: tuple[float, int]) -> _TeamFile:
    try:
        if MARKER not in path.read_text(encoding="utf-8", errors="replace"):
            return _TeamFile(sig, [])
    except OSError as exc:
        return _TeamFile(sig, [], str(exc))

    before = set(_REGISTRY)
    module_name = _TEAM_MODULE_PREFIX + path.stem
    _LOADING["file"] = path.name
    try:
        spec = cast(ModuleSpec, importlib.util.spec_from_file_location(module_name, path))
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        cast(Loader, spec.loader).exec_module(module)
    except Exception as exc:  # noqa: BLE001  <a broken team file must not break the catalog>
        for node_type in set(_REGISTRY) - before:
            del _REGISTRY[node_type]
        sys.modules.pop(module_name, None)
        return _TeamFile(sig, [], f"{type(exc).__name__}: {exc}")
    finally:
        _LOADING.pop("file", None)
    return _TeamFile(sig, sorted(set(_REGISTRY) - before))
