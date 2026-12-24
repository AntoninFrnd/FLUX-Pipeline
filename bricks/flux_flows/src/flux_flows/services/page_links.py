"""page_links.py — what a TOOL page reads from flows (04_PAGES_TOOL §4, ADR 0068).

Since ADR 0068 a page no longer starts flows (an InputsPageReader node in the flow picks
the page, see page_inputs.py). The only page -> flow link left is a data widget showing
an interface output of a flow's last run (source: flow + output).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from flux_flows.core.model import Flow
from flux_flows.core.pages import Page, iter_widgets
from flux_flows.infrastructure import page_store
from flux_flows.infrastructure.store import FlowStoreError

Roots = Mapping[str, Path | None]


# -- index --------------------------------------------------------------------


def page_links(page: Page) -> list[dict[str, Any]]:
    """Every link of *page* to a flow: {widget, label, kind, role: source, flow, output}."""
    out: list[dict[str, Any]] = []
    for w in iter_widgets(page):
        base = {"widget": w.id, "label": w.label or w.id, "kind": w.kind}
        if w.source is not None and w.source.flow is not None:
            out.append({**base, "role": "source", "flow": w.source.flow, "output": w.source.output})
    return out


def all_links(page_roots: Roots) -> list[dict[str, Any]]:
    """Links of every readable page of team and project (shadowed pages included:
    they still exist and a TD may un-hide them)."""
    out: list[dict[str, Any]] = []
    for entry in page_store.list_pages(page_roots):
        if entry["error"]:
            continue
        try:
            page = page_store.read_page(page_roots, entry["scope"], entry["id"])["page"]
        except FlowStoreError:
            continue
        for link in page_links(page):
            out.append(
                {
                    "page": entry["id"],
                    "page_label": entry["label"],
                    "scope": entry["scope"],
                    "shadowed": entry["shadowed"],
                    **link,
                }
            )
    return out


def index(page_roots: Roots) -> dict[str, list[dict[str, Any]]]:
    """GET /flows/pages/links: {flow: [{page, scope, widget, kind, role, ...}]}."""
    out: dict[str, list[dict[str, Any]]] = {}
    for link in all_links(page_roots):
        out.setdefault(link["flow"], []).append({k: v for k, v in link.items() if k != "flow"})
    return out


def broken_by(flow: Flow, links: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Links of the pages to *flow* that this version of the flow breaks (W_PAGE_LINK_BROKEN)."""
    outputs = {o.id for o in flow.interface.outputs}
    out: list[dict[str, Any]] = []
    for link in links:
        if link.get("flow", flow.name) != flow.name:
            continue
        if link["role"] == "source" and link["output"] not in outputs:
            gone = link["output"]
            out.append({**link, "reason_fr": f"sortie `{gone}` disparue", "reason_en": f"output `{gone}` gone"})
    return out
