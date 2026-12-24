"""Checks of the shape of a flow: cycles, loops, what runs before what, and the variables."""

from __future__ import annotations

from collections.abc import Iterable
from collections.abc import Set as AbstractSet

from flux_flows.core.model import (
    SUBNET_TYPE,
    Link,
    Node,
)
from flux_flows.services.check_net import (
    BLOCKS,
    ENDS,
    LOOP_RISKY,
    PAGE_NODE,
    WHILE_BEGIN,
    Issue,
    Net,
    new_fix,
    new_issue,
    split,
)

# -- exec structure (top level only) -------------------------------------------------


def check_cycles(net: Net, issues: list[Issue]) -> None:
    """E_EXEC_CYCLE: a loop of exec links (blocks loop by Begin / End, never by links) or of data links."""
    for kind, succ in (
        ("exec", {n: [d for _, d in net.exec_succ[n]] for n in net.nodes}),
        ("data", {n: sorted(net.data_succ[n]) for n in net.nodes}),
    ):
        state: dict[str, int] = {}
        for root in net.nodes:
            if state.get(root):
                continue
            stack = [(root, iter(succ[root]))]
            state[root] = 1
            while stack:
                cur, it = stack[-1]
                nxt = next(it, None)
                if nxt is None:
                    state[cur] = 2
                    stack.pop()
                    continue
                if state.get(nxt) == 1:
                    link = _find_link(net, cur, nxt, kind)
                    fr = (
                        f"Le lien {cur} -> {nxt} revient en arriere : utilise un bloc For ou While"
                        if kind == "exec"
                        else f"Les donnees de {cur} et {nxt} dependent l'une de l'autre"
                    )
                    en = (
                        f"The link {cur} -> {nxt} goes back: use a For or While block"
                        if kind == "exec"
                        else f"The data of {cur} and {nxt} depend on each other"
                    )
                    issues.append(
                        new_issue(
                            "E_EXEC_CYCLE",
                            nxt,
                            fr,
                            en,
                            link=link,
                            fix=new_fix("remove_link", **{"from": link.from_, "to": link.to}) if link else None,
                        )
                    )
                elif not state.get(nxt):
                    state[nxt] = 1
                    stack.append((nxt, iter(succ[nxt])))


def _find_link(net: Net, src: str, dst: str, kind: str) -> Link | None:
    for link in net.good_links:
        s, sport = split(link.from_)
        d, _ = split(link.to)
        is_exec = net.outputs(s).get(sport) == "exec"
        if s == src and d == dst and is_exec == (kind == "exec"):
            return link
    return None


def _reach(net: Net, starts: Iterable[str], stop: AbstractSet[str] = frozenset()) -> set[str]:
    seen: set[str] = set()
    todo = [s for s in starts if s not in stop]
    while todo:
        cur = todo.pop()
        if cur in seen:
            continue
        seen.add(cur)
        for _, target in net.exec_succ.get(cur, ()):
            if target not in stop and target not in seen:
                todo.append(target)
    return seen


def check_blocks(net: Net, issues: list[Issue]) -> dict[str, tuple[str, set[str]]]:
    """E_BLOCK_UNBALANCED. Returns {begin: (end, body nodes)} for the sound blocks."""
    ends: dict[str, list[str]] = {}
    for nid, node in net.nodes.items():
        if node.type in ENDS:
            begin = str(node.params.get("begin") or "")
            target = net.nodes.get(begin)
            if target is None or target.type != ENDS[node.type]:
                issues.append(
                    new_issue(
                        "E_BLOCK_UNBALANCED",
                        nid,
                        f"{net.name(nid)} ne pointe aucun {ENDS[node.type].split('.')[1]} (parametre begin)",
                        f"{net.name(nid)} points to no matching Begin (begin parameter)",
                        port="begin",
                    )
                )
                continue
            ends.setdefault(begin, []).append(nid)
    sound: dict[str, tuple[str, set[str]]] = {}
    for nid, node in net.nodes.items():
        if node.type not in BLOCKS:
            continue
        found = ends.get(nid, [])
        if not found:
            issues.append(
                new_issue(
                    "E_BLOCK_UNBALANCED",
                    nid,
                    f"{net.name(nid)} n'a pas de End",
                    f"{net.name(nid)} has no End",
                    fix=new_fix("add_block_end", begin=nid, type=BLOCKS[node.type]),
                )
            )
            continue
        for extra in found[1:]:
            issues.append(
                new_issue(
                    "E_BLOCK_UNBALANCED",
                    extra,
                    f"{net.name(nid)} a deja un End ({found[0]})",
                    f"{net.name(nid)} already has an End ({found[0]})",
                )
            )
        sound[nid] = (found[0], set())
    # Bodies: what the loop output reaches before the End (nested blocks included).
    for begin, (end, body) in sound.items():
        after = _reach(net, [d for _, d in net.exec_succ[end]])
        start = [d for p, d in net.exec_succ[begin] if p == "loop"]
        body.update(_reach(net, start, stop={end}))
        if begin in body:
            continue  # an exec cycle, reported by check_cycles
        for other_end in {e for b, (e, _) in sound.items() if b != begin} & body:
            other_begin = net.nodes[other_end].params.get("begin")
            if other_begin not in body:
                issues.append(
                    new_issue(
                        "E_BLOCK_UNBALANCED",
                        other_end,
                        f"Les blocs {begin} et {other_begin} se croisent",
                        f"Blocks {begin} and {other_begin} cross each other",
                    )
                )
        leaks = sorted((body & after) - {end})
        if leaks:
            issues.append(
                new_issue(
                    "E_BLOCK_UNBALANCED",
                    leaks[0],
                    f"La chaine du corps de {net.name(begin)} sort du bloc par {leaks[0]}",
                    f"The body chain of {net.name(begin)} leaves the block through {leaks[0]}",
                )
            )
    return sound


def _dominators(net: Net, nodes: set[str], preds: dict[str, set[str]], roots: set[str]) -> dict[str, set[str]]:
    dom: dict[str, set[str]] = {}
    for n in nodes:
        dom[n] = {n} if n in roots else set(nodes)
    changed = True
    while changed:
        changed = False
        for n in nodes:
            if n in roots:
                continue
            ps = [dom[p] for p in preds.get(n, ()) if p in nodes]
            new = ({n} | ps[0].intersection(*ps[1:])) if ps else {n}
            if new != dom[n]:
                dom[n], changed = new, True
    return dom


def check_flow_structure(net: Net, issues: list[Issue], sound: dict[str, tuple[str, set[str]]]) -> None:
    """E_NO_EVENT, E_DATA_BEFORE_PRODUCED, E_VAR_NEVER_SET, W_ISOLATED_NODE, loop warnings."""
    events: list[str] = []
    for nid in sorted(net.nodes):
        if net.is_event(nid) and net.specs[nid] is not None:
            events.append(nid)
    if not events:
        issues.append(
            new_issue(
                "E_NO_EVENT",
                None,
                "Ce flow n'a pas de node de depart",
                "This flow has no start node",
                fix=new_fix("add_node", type="event.button"),
            )
        )
    reached = _reach(net, events)
    # Dominance over the exec graph, plus Begin -> End (an empty list skips the body).
    preds = {n: set(net.exec_preds[n]) for n in net.nodes}
    for begin, (end, _) in sound.items():
        preds[end].add(begin)
    dom = _dominators(net, reached, preds, set(events))
    in_body: dict[str, str] = {}
    for begin, (_, body) in sound.items():
        for n in body:
            in_body[n] = begin

    def chain_readers(nid: str, seen: set[str]) -> set[str]:
        if net.runs_in_chain(nid):
            return {nid}
        out: set[str] = set()
        for nxt in net.data_succ[nid]:
            if nxt not in seen:
                seen.add(nxt)
                out |= chain_readers(nxt, seen)
        return out

    for (dst, dport), link in net.data_in.items():
        src, _ = split(link.from_)
        if not net.runs_in_chain(src) or net.nodes[src].type == PAGE_NODE:
            # An InputsPageReader that did not start the run gives the page defaults.
            continue
        for reader in sorted(chain_readers(dst, {dst})):
            if reader == src or reader not in reached:
                continue
            if net.nodes[reader].type in ENDS and in_body.get(src) == net.nodes[reader].params.get("begin"):
                continue  # End.collect reads its body
            if net.nodes[reader].type == WHILE_BEGIN and in_body.get(src) == reader:
                continue  # the While condition is read again after each turn
            if src not in dom.get(reader, set()):
                issues.append(
                    new_issue(
                        "E_DATA_BEFORE_PRODUCED",
                        dst,
                        f"{dst} lit {src}, qui n'est pas execute avant lui",
                        f"{dst} reads {src}, which does not run before it",
                        port=dport,
                        link=link,
                    )
                )
                break
    # Variables read but never written.
    written = _written_variables(net.nodes.values())
    defaults = {v.name for v in net.flow.variables if v.default is not None}
    for nid, node in net.nodes.items():
        name = str(node.params.get("name") or "")
        if node.type == "data.get_variable" and name in net.var_types and name not in written | defaults:
            issues.append(
                new_issue(
                    "E_VAR_NEVER_SET",
                    nid,
                    f"La variable `{name}` est lue mais jamais ecrite",
                    f"Variable `{name}` is read but never written",
                    port="name",
                    fix=new_fix("add_set_variable", name=name, node=nid),
                )
            )
    # Isolated nodes.
    for nid in net.nodes:
        if net.specs.get(nid) is None and net.nodes[nid].type != SUBNET_TYPE:
            continue
        if nid not in net.linked:
            issues.append(
                new_issue(
                    "W_ISOLATED_NODE",
                    nid,
                    f"{nid} n'est relie a rien",
                    f"{nid} is linked to nothing",
                    fix=new_fix("remove_node", node=nid),
                )
            )
        elif net.runs_in_chain(nid) and nid not in reached:
            issues.append(
                new_issue(
                    "W_ISOLATED_NODE",
                    nid,
                    f"{nid} n'est jamais atteint depuis un evenement",
                    f"{nid} is never reached from an event",
                    fix=new_fix("remove_node", node=nid),
                )
            )
    # Loop warnings.
    for begin, (_, body) in sound.items():
        for nid in sorted(body):
            if net.nodes[nid].type in LOOP_RISKY:
                spec = net.specs.get(nid)
                label = spec.label if spec else net.nodes[nid].type
                issues.append(
                    new_issue(
                        "W_DESTRUCTIVE_IN_LOOP", nid, f"{label} s'execute a chaque tour", f"{label} runs at each turn"
                    )
                )
        if net.nodes[begin].type == WHILE_BEGIN and not _while_can_exit(net, begin, body):
            issues.append(
                new_issue(
                    "W_WHILE_NO_EXIT",
                    begin,
                    "Ce While ne s'arretera qu'au plafond de tours",
                    "This While only stops at the turn ceiling",
                    port="condition",
                )
            )


def _written_variables(nodes: Iterable[Node]) -> set[str]:
    """Names of the variables the SetVariable nodes among *nodes* write."""
    names: set[str] = set()
    for node in nodes:
        if node.type == "data.set_variable":
            names.add(str(node.params.get("name") or ""))
    return names


def _while_can_exit(net: Net, begin: str, body: set[str]) -> bool:
    if any(net.nodes[n].type == "operator.break_loop" for n in body):
        return True
    link = net.data_in.get((begin, "condition"))
    if link is None:
        return False
    written = _written_variables(net.nodes[n] for n in body)
    todo = [split(link.from_)[0]]
    seen: set[str] = set()
    while todo:
        cur = todo.pop()
        if cur in seen:
            continue
        seen.add(cur)
        node = net.nodes[cur]
        if cur in body or (node.type == "data.get_variable" and str(node.params.get("name") or "") in written):
            return True
        if cur == begin:
            continue
        for (d, _), incoming in net.data_in.items():
            if d == cur:
                todo.append(split(incoming.from_)[0])
    return False
