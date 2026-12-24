"""Checks of what a flow reaches: other flows, pages, and nodes that delete or overwrite."""

from __future__ import annotations

from collections.abc import Callable

from flux_flows.core.model import (
    Flow,
)
from flux_flows.nodes.registry import flag_on
from flux_flows.services.check_net import FLOW_CALL, MAX_SUBFLOW_DEPTH, Env, Issue, Net, new_issue, spec_of, title


def check_subflows(net: Net, issues: list[Issue], env: Env) -> None:
    if env.flow_loader is None:
        return
    me = net.flow.name
    for nid, node in net.nodes.items():
        if node.type != FLOW_CALL:
            continue
        called = str(node.params.get("flow") or "")
        if not called:
            continue
        path = _call_chain(called, env.flow_loader, [me])
        if path:
            issues.append(new_issue("E_SUBFLOW_CYCLE", nid, " appelle ".join(path), " calls ".join(path), port="flow"))


def _call_chain(name: str, loader: Callable[[str], Flow | None], chain: list[str]) -> list[str] | None:
    """The call chain when *name* loops back or goes deeper than 8, else None."""
    chain = [*chain, name]
    if name in chain[:-1] or len(chain) > MAX_SUBFLOW_DEPTH + 1:
        return chain
    try:
        flow = loader(name)
    except Exception:  # noqa: BLE001 - an unreadable flow is reported by the node that calls it
        flow = None
    if flow is None:
        return None
    for node in flow.nodes.values():
        if node.type == FLOW_CALL and node.params.get("flow"):
            found = _call_chain(str(node.params["flow"]), loader, chain)
            if found:
                return found
    return None


def destructive_nodes(flow: Flow) -> list[str]:
    """Top-level node ids whose `!` is on (destructive flag true for their params)."""
    out: list[str] = []
    for nid, node in flow.nodes.items():
        spec = spec_of(node)
        if spec is not None and not node.bypass and flag_on(spec.destructive, spec, node.params):
            out.append(nid)
    return out


def check_destructive(flow: Flow, issues: list[Issue], env: Env) -> None:
    tested = set(env.tested) if env.tested is not None else set[str]()
    for nid in destructive_nodes(flow):
        if nid not in tested:
            label = title(flow, nid)
            issues.append(
                new_issue(
                    "W_DESTRUCTIVE_UNTESTED",
                    nid,
                    f"{label} {nid} n'a jamais ete teste a blanc",
                    f"{label} {nid} was never dry run",
                )
            )


# -- entry points --------------------------------------------------------------------


def check_pages(flow: Flow, issues: list[Issue], env: Env) -> None:
    """Page nodes: the page exists, and every linked button or field is still in it."""
    from flux_flows.services import page_inputs  # noqa: PLC0415 - read at the call, like the modules above

    if env.page_lookup is None:
        return
    for nid, node in page_inputs.page_nodes(flow):
        page_id = str(node.params.get("page") or "")
        if not page_id:
            continue  # E_REQUIRED_EMPTY
        page = env.page_lookup(page_id)
        if page is None:
            issues.append(
                new_issue(
                    "E_PAGE_NOT_FOUND",
                    nid,
                    f"Page {nid} : la page TOOL `{page_id}` n'existe pas",
                    f"Page {nid}: the TOOL page `{page_id}` does not exist",
                    port="page",
                )
            )
            continue
        for port, _reason in page_inputs.broken_links(flow, nid, page):
            issues.append(
                new_issue(
                    "W_PAGE_LINK_BROKEN",
                    nid,
                    f"Page {nid} : `{port}` n'est plus dans la page {page.label or page_id} : "
                    "rafraichis les ports (selectionne le node) et refais le lien",
                    f"Page {nid}: `{port}` is no longer in the page {page.label or page_id}: "
                    "refresh the ports (select the node) and link again",
                    port=port,
                )
            )
