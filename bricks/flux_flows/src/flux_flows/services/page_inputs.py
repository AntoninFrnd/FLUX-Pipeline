"""page_inputs.py — the Page node: a flow picks its TOOL page (ADR 0068).

The link goes one way, flow -> page: an event.page_inputs node (InputsPageReader) names a page and copies its
buttons (one exec output each) and fields (one data output each) into params.ports, the
same way a FlowCall copies the interface of the flow it calls. The page knows nothing
about flows; who listens to a page is found by reading the flows.

A click runs every ACTIVE flow (perso of the clicker, team, project) whose active version
has a Page node on that page with a link out of that button. Started another way
(Schedule, editor Run, FlowCall), the data outputs of the node give the page defaults.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from flux_flows.core.model import Flow, Node
from flux_flows.core.pages import VALUE_KINDS, Page, iter_widgets
from flux_flows.infrastructure import locations, page_store, store
from flux_flows.infrastructure.store import FlowStoreError
from flux_flows.nodes.contract import EXEC_KEY

PAGE_NODE = "event.page_inputs"
# Own output of the node, whatever the page (a widget with this id is left out). The
# clicked button is not a data output: it is the exec output that fires (2026-10-25).
OWN_OUTPUTS = ("values",)
# Field kind -> type of its output on the node (04 §3).
TYPE_FOR_KIND = {
    "float": "float",
    "int": "int",
    "text": "str",
    "path": "path",
    "dir": "dir",
    "toggle": "bool",
    "select": "str",
    "list": "list[str]",
}

Roots = Mapping[str, Path | None]


def ports_of(page: Page) -> dict[str, Any]:
    """params.ports of a Page node on *page*: {outputs: {id: type}, labels: {id: label}}."""
    outputs: dict[str, str] = {}
    labels: dict[str, str] = {}
    for w in iter_widgets(page):
        if w.id in OWN_OUTPUTS:
            continue
        if w.kind == "button":
            outputs[w.id] = "exec"
        elif w.kind in VALUE_KINDS:
            outputs[w.id] = TYPE_FOR_KIND[w.kind]
        else:
            continue
        labels[w.id] = w.label or w.id
    return {"outputs": outputs, "labels": labels}


def defaults_of(page: Page) -> dict[str, Any]:
    defaults: dict[str, Any] = {}
    for widget in iter_widgets(page):
        if widget.kind in VALUE_KINDS and widget.id not in OWN_OUTPUTS:
            defaults[widget.id] = widget.default
    return defaults


def load_page(page_id: str, project: str | None) -> Page | None:
    """The winning page *page_id* (project > team), None when absent or unreadable."""
    if not page_id:
        return None
    try:
        roots = locations.page_roots(project)
        scope = page_store.resolve(roots, page_id)
        shipped = roots.get("shipped")
        # A template: its defaults stay readable (shipped example flows).
        if scope is None and shipped is not None and page_store.page_file(shipped, page_id).is_file():
            scope = "shipped"
        return page_store.read_page(roots, scope, page_id)["page"] if scope else None
    except (FlowStoreError, ValueError, OSError):
        return None


def page_nodes(flow: Flow, page_id: str | None = None) -> list[tuple[str, Node]]:
    found: list[tuple[str, Node]] = []
    for nid, node in sorted(flow.nodes.items()):
        if node.type != PAGE_NODE:
            continue
        if page_id is None or str(node.params.get("page") or "") == page_id:
            found.append((nid, node))
    return found


def port_types(node: Node) -> dict[str, str]:
    """{port: type} of the outputs a Page node copied from its page."""
    ports = cast("dict[str, Any]", node.params.get("ports") or {})
    return cast("dict[str, str]", ports.get("outputs") or {})


def _wired_ports(flow: Flow, nid: str) -> set[str]:
    """Output ports of the node *nid* a link leaves from."""
    return {link.from_.split(".", 1)[1] for link in flow.links if link.from_.split(".", 1)[0] == nid}


def linked_buttons(flow: Flow, nid: str) -> list[str]:
    """Buttons of the Page node *nid* that start something (a link out of their exec port)."""
    wired = _wired_ports(flow, nid)
    buttons: list[str] = []
    for port, kind in port_types(flow.nodes[nid]).items():
        if kind == "exec" and port in wired:
            buttons.append(port)
    return buttons


def node_outputs(node: Node, page: Page | None, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Outputs of a Page node: the values of the click and the exec output of the clicked
    button (EXEC_KEY) when the run was started by a click on its page, else the page defaults."""
    page_id = str(node.params.get("page") or "")
    if payload.get("page") == page_id and payload.get("button"):
        values = dict(payload.get("values") or {})
        base = defaults_of(page) if page is not None else {}
        values = {**base, **values}
        return {**values, "values": values, EXEC_KEY: str(payload["button"])}
    if page is not None:
        values = defaults_of(page)
    else:
        ports = cast("dict[str, Any]", node.params.get("ports") or {})
        snap = cast("dict[str, Any]", ports.get("defaults") or {})
        values = dict(snap)
    return {**values, "values": values}


def broken_links(flow: Flow, nid: str, page: Page | None) -> list[tuple[str, str]]:
    """(port, reason) for each linked output of the Page node *nid* the page no longer has."""
    if page is None:
        return []
    have = ports_of(page)["outputs"]
    out: list[tuple[str, str]] = []
    for port in sorted(_wired_ports(flow, nid)):
        if port in OWN_OUTPUTS:
            continue
        if port not in have:
            out.append((port, f"`{port}` n'est plus dans la page {page.id}"))
    return out


# -- who listens to a page -------------------------------------------------------


def _active_flows(flow_roots: Roots) -> list[tuple[str, str, int]]:
    """(scope, name, active_version) of every active flow of the readable scopes."""
    out: list[tuple[str, str, int]] = []
    for scope in ("perso", "team", "project"):
        root = flow_roots.get(scope)
        if root is None or not Path(root).is_dir():
            continue
        for name, version in store.active_names(Path(root)):
            out.append((scope, name, version))
    return out


def listeners(flow_roots: Roots, page_id: str) -> dict[str, list[dict[str, Any]]]:
    """{button: [{flow, scope, version, node}]}: the active flows a click on *button* runs.
    A flow hidden by a higher scope of the same name is skipped (store.resolve)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for scope, name, version in _active_flows(flow_roots):
        if store.resolve(flow_roots, name) != scope:
            continue
        try:
            flow = store.read_flow(flow_roots, scope, name, version)["flow"]
        except FlowStoreError:
            continue
        for nid, _node in page_nodes(flow, page_id):
            for button in linked_buttons(flow, nid):
                out.setdefault(button, []).append({"flow": name, "scope": scope, "version": version, "node": nid})
    return out


def uses(flow_roots: Roots, page_id: str) -> list[dict[str, Any]]:
    """Flows (working file) with a Page node on *page_id*, active or not, for the page
    editor ("lance par") : [{flow, scope, label, active, buttons, fields}]."""
    out: list[dict[str, Any]] = []
    for entry in store.list_flows(flow_roots):
        scope, name = entry.get("scope"), entry.get("name")
        if not scope or not name or entry.get("error") or entry.get("shadowed"):
            continue
        try:
            flow = store.read_flow(flow_roots, scope, name)["flow"]
        except FlowStoreError:
            continue
        for nid, node in page_nodes(flow, page_id):
            used = _wired_ports(flow, nid)
            ports = port_types(node)
            fields = used & ports.keys()
            out.append(
                {
                    "flow": name,
                    "scope": scope,
                    "label": entry.get("label") or name,
                    "active": bool(entry.get("active")),
                    "node": nid,
                    "buttons": sorted(p for p in used if ports.get(p) == "exec"),
                    "fields": sorted(p for p in fields if ports[p] != "exec"),
                }
            )
    return out


def first_button(node: Node) -> str:
    """Editor Run without a click: the first button of the node."""
    return next((p for p, t in port_types(node).items() if t == "exec"), "")
