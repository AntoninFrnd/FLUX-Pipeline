"""The validation of a flow (01_ARCHITECTURE §8, 00_LOGIQUE §11). P4.

validate.py is the truth: save (state.json ``valid``), run (refused on an error),
activation, and POST /flows/validate (the editor calls it, debounce 300 ms).
Saving stays possible with errors (quit = Ctrl+S). Each Issue says what, why and,
when it is obvious, a one-click ``fix`` {kind, args} the editor applies then
revalidates. Codes: exactly the table of 01 §8, nothing invented.

Design choices:
  * Pure function of the document + an Env (roots, project, flow loader, dry-run
    result): no I/O of its own except the registry (team nodes reloaded once).
  * No false positive over a clever guess: an output still typed ``any`` after
    propagation (GetVariable, FlowInput, ForEach item, pass-through nodes) is not
    type checked; a variable written anywhere counts as written (proposition).
  * Only the top-level network is executed (subnets are not run yet, ADR 0058):
    a subnet's inner network gets the node and link checks, not the exec checks.
  * E_DESTRUCTIVE_UNCONFIRMED compares two documents, so it is its own function
    (unconfirmed_destructive), called by PUT / increment, not by validate().
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable

from flux_flows.core.model import (
    SUBNET_TYPE,
    Flow,
    FlowSchemaError,
    iter_nodes,
    parse_flow,
    v1_limit_issues,
)
from flux_flows.nodes import registry
from flux_flows.services.check_calls import check_destructive, check_pages, check_subflows, destructive_nodes
from flux_flows.services.check_graph import check_blocks, check_cycles, check_flow_structure
from flux_flows.services.check_net import ERROR, Env, Issue, Net, new_issue, title
from flux_flows.services.check_nodes import cap, check_bricks, check_links, check_nodes


def validate(flow: Flow, env: Env | None = None) -> list[Issue]:
    """Every issue of *flow*, errors first, then by node."""
    env = env or Env()
    _ensure_team_nodes(flow)
    issues: list[Issue] = []
    for item in v1_limit_issues(flow):
        issues.append(
            new_issue(
                "E_PARAM_INVALID",
                item["node"],
                cap(item["message"]),
                "Farm mode no longer exists: use the Dispatcher nodes (Submit, RenderShot)",
                port="mode",
            )
        )
    top = Net(flow, flow.nodes, flow.links)
    check_links(top, issues)
    check_nodes(top, issues, env)
    check_bricks(flow, issues, env)
    check_cycles(top, issues)
    sound = check_blocks(top, issues)
    check_flow_structure(top, issues, sound)
    check_subflows(top, issues, env)
    check_destructive(flow, issues, env)
    for nid, node in flow.nodes.items():
        if node.type == SUBNET_TYPE:
            inner = Net(flow, node.nodes or {}, node.links or [])
            sub: list[Issue] = []
            check_links(inner, sub)
            check_nodes(inner, sub, env)
            for issue in sub:
                issue.message_fr, issue.message_en = f"[{nid}] {issue.message_fr}", f"[{nid}] {issue.message_en}"
            issues += sub
    if env.page_lookup is not None:
        check_pages(flow, issues, env)
    if env.page_links:
        from flux_flows.services import page_links  # noqa: PLC0415

        for broken in page_links.broken_by(flow, env.page_links):
            issues.append(
                new_issue(
                    "W_PAGE_LINK_BROKEN",
                    None,
                    f"Ce changement casse la page {broken['page_label']} ({broken['label']} : {broken['reason_fr']})",
                    f"This change breaks the page {broken['page_label']} ({broken['label']}: {broken['reason_en']})",
                )
            )
    if env.shipped_changed:
        issues.append(
            new_issue(
                "W_SHIPPED_CHANGED",
                None,
                "Le flow livre a change depuis ta copie",
                "The shipped flow changed since your copy",
            )
        )
    issues.sort(key=lambda i: (i.level != ERROR, i.node or "", i.code))
    return issues


def validate_document(doc: object, env: Env | None = None) -> tuple[Flow | None, list[Issue]]:
    """Parse then validate an editor document; a schema error is one E_SCHEMA issue."""
    try:
        flow = parse_flow(doc)
    except FlowSchemaError as exc:
        return None, [new_issue("E_SCHEMA", None, str(exc), str(exc))]
    return flow, validate(flow, env)


def errors(issues: Iterable[Issue], *, dry_run: bool = False) -> list[Issue]:
    """The issues that block a run. A type mismatch does not block a dry run."""
    blocking: list[Issue] = []
    for issue in issues:
        if issue.level != ERROR:
            continue
        if not (dry_run and issue.code == "E_TYPE_MISMATCH"):
            blocking.append(issue)
    return blocking


def unconfirmed_destructive(flow: Flow, previous: Flow | None, confirmed: Iterable[str]) -> list[Issue]:
    """E_DESTRUCTIVE_UNCONFIRMED: `!` nodes added (or switched to a destructive mode)
    since *previous* (None = new file: all of them) and missing from *confirmed*."""
    before = set(destructive_nodes(previous)) if previous is not None else set[str]()
    ok = set(confirmed)
    out: list[Issue] = []
    for nid in destructive_nodes(flow):
        if nid in before or nid in ok:
            continue
        label = title(flow, nid)
        out.append(
            new_issue(
                "E_DESTRUCTIVE_UNCONFIRMED",
                nid,
                f"{label} {nid} doit etre valide au curseur",
                f"{label} {nid} must be confirmed with the slider",
            )
        )
    return out


def _ensure_team_nodes(flow: Flow) -> None:
    for _, node in iter_nodes(flow):
        if node.type != SUBNET_TYPE and registry.get_node(node.type) is None:
            break
    else:
        return
    # A team node the catalog has not loaded yet; a folder that cannot be read leaves it unknown.
    with contextlib.suppress(Exception):
        from flux_flows.infrastructure.locations import team_nodes_dir  # noqa: PLC0415

        registry.load_team_nodes(team_nodes_dir())
