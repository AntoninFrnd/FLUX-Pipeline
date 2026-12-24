"""Checks of each node and link: ports, values, paths and the session a node runs in."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any

from flux_flows.core import patterns, resolver
from flux_flows.core.model import (
    SUBNET_TYPE,
    Flow,
    Node,
    iter_nodes,
)
from flux_flows.core.ports import ProjectSetupError, plugged_ports
from flux_flows.core.types import can_connect
from flux_flows.nodes import registry
from flux_flows.nodes.data import cast_literal
from flux_flows.nodes.registry import NodeSpec, Port, flag_on
from flux_flows.services.check_net import (
    FAST_EVERY_S,
    FLOW_CALL,
    FOR_BEGIN,
    MIN_EVERY_S,
    MIN_SCENE_EVERY_S,
    SCENE_OPENED,
    SCHEDULE,
    Env,
    Issue,
    Net,
    new_fix,
    new_issue,
    split,
)

INSTANCE_RE = re.compile(r"^session\.[a-z0-9]+_instance$")
_FLUX_HEAD_RE = re.compile(r"^(\$FLUX|\$\{FLUX\})(?=$|[/\\])")


def _literal(node: Node, name: str) -> Any:  # noqa: ANN401
    value = node.params.get(name)
    return None if value == "" else value


def _in_choices(value: object, choices: Iterable[object]) -> bool:
    """A literal against the choices of its param (exact value, the editor offers them in a menu)."""
    kind = type(value)
    same_kind = [choice for choice in choices if type(choice) is kind]
    return value in same_kind


def _templated(value: object) -> bool:
    return isinstance(value, str) and any(c in value for c in "{$")


# -- the checks -------------------------------------------------------------------


def check_links(net: Net, issues: list[Issue]) -> None:
    """E_LINK_INVALID, E_TYPE_MISMATCH; fills the graph of the good links."""
    seen_data: set[tuple[str, str]] = set()
    for link in net.links:
        src, sport = split(link.from_)
        dst, dport = split(link.to)
        if src not in net.nodes or dst not in net.nodes:
            missing = src if src not in net.nodes else dst
            issues.append(
                new_issue(
                    "E_LINK_INVALID",
                    dst if dst in net.nodes else src,
                    f"Le lien {link.from_} -> {link.to} vise le node `{missing}` qui n'existe pas",
                    f"The link {link.from_} -> {link.to} targets node `{missing}`, which does not exist",
                    fix=new_fix("remove_link", **{"from": link.from_, "to": link.to}),
                    link=link,
                )
            )
            continue
        if net.specs[src] is None or net.specs[dst] is None:
            continue  # unknown node: E_UNKNOWN_NODE says it
        net.linked.update((src, dst))
        outs, ins = net.outputs(src), net.inputs(dst)
        dyn_src, dyn_dst = net.nodes[src].type == FLOW_CALL, net.nodes[dst].type == FLOW_CALL
        remove = new_fix("remove_link", **{"from": link.from_, "to": link.to})
        if sport not in outs and not dyn_src:
            if sport in net.inputs(src):
                fr, en = (
                    f"Le lien part de l'entree `{sport}` de {net.name(src)} : un lien va d'une sortie vers une entree",
                    f"The link starts from input `{sport}` of {net.name(src)}: a link goes from an output to an input",
                )
            else:
                fr, en = f"{net.name(src)} n'a pas de sortie `{sport}`", f"{net.name(src)} has no output `{sport}`"
            issues.append(new_issue("E_LINK_INVALID", src, fr, en, port=sport, fix=remove, link=link))
            continue
        if dport not in ins and not dyn_dst:
            if net.is_event(dst) and dport == "exec":
                fr, en = (
                    f"{net.name(dst)} est un evenement : rien ne s'execute avant lui",
                    f"{net.name(dst)} is an event: nothing runs before it",
                )
            elif dport in net.outputs(dst):
                fr, en = (
                    f"Le lien arrive sur la sortie `{dport}` de {net.name(dst)} : un lien va d'une sortie "
                    "vers une entree",
                    f"The link ends on output `{dport}` of {net.name(dst)}: a link goes from an output to an input",
                )
            else:
                fr, en = f"{net.name(dst)} n'a pas d'entree `{dport}`", f"{net.name(dst)} has no input `{dport}`"
            issues.append(new_issue("E_LINK_INVALID", dst, fr, en, port=dport, fix=remove, link=link))
            continue
        if dport in ins and not ins[dport].wirable:
            issues.append(
                new_issue(
                    "E_LINK_INVALID",
                    dst,
                    f"`{dport}` de {net.name(dst)} est une constante : saisis sa valeur, pas de lien",
                    f"`{dport}` of {net.name(dst)} is a constant: type its value, no link",
                    port=dport,
                    fix=remove,
                    link=link,
                )
            )
            continue
        src_type = outs.get(sport, "any")
        dst_type = ins[dport].type if dport in ins else "any"
        if (src_type == "exec") != (dst_type == "exec"):
            issues.append(
                new_issue(
                    "E_TYPE_MISMATCH",
                    dst,
                    "Un lien d'execution relie seulement deux ports d'execution",
                    "An execution link only joins two execution ports",
                    port=dport,
                    fix=remove,
                    link=link,
                )
            )
            continue
        if src_type == "exec":
            if (src, sport) in net.exec_out:
                issues.append(
                    new_issue(
                        "E_LINK_INVALID",
                        src,
                        f"La sortie `{sport}` de {net.name(src)} a deja une suite : plusieurs suites, utilise Sequence",
                        f"Output `{sport}` of {net.name(src)} already has a next node: for several, use Sequence",
                        port=sport,
                        fix=remove,
                        link=link,
                    )
                )
                continue
            net.exec_out[(src, sport)] = dst
            net.exec_succ[src].append((sport, dst))
            net.exec_preds[dst].add(src)
            net.good_links.append(link)
            continue
        if (dst, dport) in seen_data:
            issues.append(
                new_issue(
                    "E_LINK_INVALID",
                    dst,
                    "Une entree donnee n'accepte qu'un lien",
                    "A data input takes one link only",
                    port=dport,
                    fix=remove,
                    link=link,
                )
            )
            continue
        seen_data.add((dst, dport))
        net.data_in[(dst, dport)] = link
        net.data_succ[src].add(dst)
        net.good_links.append(link)
    # Types once every data link is known (propagation follows the links).
    for (dst, dport), link in net.data_in.items():
        src, sport = split(link.from_)
        src_type = net.out_type(src, sport)
        ins = net.inputs(dst)
        dst_type = ins[dport].type if dport in ins else "any"
        if "any" in src_type:
            continue  # unknown until run time (see the header)
        conn = can_connect(src_type, dst_type)
        if conn.status == "incompatible":
            fix = new_fix(conn.fix, **{"from": link.from_, "to": link.to}) if conn.fix else None
            issues.append(
                new_issue("E_TYPE_MISMATCH", dst, conn.reason_fr, conn.reason_en, port=dport, fix=fix, link=link)
            )


def check_bricks(flow: Flow, issues: list[Issue], env: Env) -> None:
    """E_UNKNOWN_NODE too for a node whose brick the project switched off: it is not in its catalogue."""
    if not env.project:
        return
    try:
        inactive = plugged_ports().settings.inactive_bricks(env.project)
    except ProjectSetupError as exc:  # which bricks are active is unknown: refused, never guessed
        issues.append(new_issue("E_UNKNOWN_NODE", None, str(exc), str(exc)))
        return
    if not inactive:
        return
    for nid, node in iter_nodes(flow):
        spec = None if node.type == SUBNET_TYPE else registry.get_node(node.type)
        brick = registry.missing_brick(spec, inactive) if spec else None
        if brick:
            issues.append(
                new_issue(
                    "E_UNKNOWN_NODE",
                    nid,
                    f"Le node `{node.type}` a besoin de la brique `{brick}`, inactive dans le projet "
                    f"{env.project} (pipe.yaml)",
                    f"Node `{node.type}` needs the brick `{brick}`, inactive in the project {env.project} (pipe.yaml)",
                )
            )


def cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def check_nodes(net: Net, issues: list[Issue], env: Env) -> None:
    """E_UNKNOWN_NODE, E_PARAM_INVALID, E_REQUIRED_EMPTY, E_UNKNOWN_TOKEN, sessions, paths."""
    names = set(net.var_types) | set(net.iface_types)
    for nid, node in net.nodes.items():
        spec = net.specs[nid]
        if node.type == SUBNET_TYPE:
            continue
        if spec is None:
            issues.append(
                new_issue(
                    "E_UNKNOWN_NODE",
                    nid,
                    f"Le node `{node.type}` est introuvable ou casse",
                    f"Node `{node.type}` is missing or broken",
                )
            )
            continue
        ports = net.inputs(nid)
        # Literal types, patterns, per-node rules.
        for pname, value in node.params.items():
            port = ports.get(pname)
            if port is None or value in (None, "") or port.type == "exec":
                continue
            if _templated(value) and port.type not in ("str", "path", "dir", "pattern", "any"):
                continue
            try:
                cast_literal(port.type, value)
            except Exception:  # noqa: BLE001 - whatever the cast raises means the value is wrong
                issues.append(
                    new_issue(
                        "E_PARAM_INVALID",
                        nid,
                        f"{net.name(nid)} : `{pname}` attend {port.type}, recu {value!r}",
                        f"{net.name(nid)}: `{pname}` expects {port.type}, got {value!r}",
                        port=pname,
                    )
                )
                continue
            if port.choices and not _templated(value) and not _in_choices(value, port.choices):
                shown = ", ".join(str(c) for c in port.choices)
                issues.append(
                    new_issue(
                        "E_PARAM_INVALID",
                        nid,
                        f"{net.name(nid)} : `{pname}` vaut {value!r}, attendu : {shown}",
                        f"{net.name(nid)}: `{pname}` is {value!r}, expected: {shown}",
                        port=pname,
                    )
                )
                continue
            if port.reserved and not _templated(value) and _in_choices(value, port.reserved):
                issues.append(
                    new_issue(
                        "E_PARAM_INVALID",
                        nid,
                        f"{net.name(nid)} : `{pname}` = {value!r} n'est pas encore disponible, choisis "
                        f"une autre option du menu",
                        f"{net.name(nid)}: `{pname}` = {value!r} is not available yet, pick another option of the menu",
                        port=pname,
                    )
                )
                continue
            if port.type == "pattern" and isinstance(value, str) and not _templated(value):
                bad = patterns.check_pattern(value)
                if bad:
                    issues.append(
                        new_issue(
                            "E_PARAM_INVALID",
                            nid,
                            f"{net.name(nid)} : motif `{pname}` : {bad}",
                            f"{net.name(nid)}: pattern `{pname}` is malformed",
                            port=pname,
                        )
                    )
        _check_node_rules(net, nid, node, issues)
        # A link into a port hidden by the node's mode (R1 retake 2): kept, but said.
        for port in ports.values():
            if port.when and (nid, port.name) in net.data_in and not registry.port_visible(spec, port, node.params):
                param = port.when[0]
                shown = node.params.get(param) or next((q.default for q in spec.params if q.name == param), "")
                issues.append(
                    new_issue(
                        "W_PORT_HIDDEN",
                        nid,
                        f"{net.name(nid)} : `{port.name}` ne sert pas quand {param} = {shown} : retire le lien ou "
                        f"change `{param}`",
                        f"{net.name(nid)}: `{port.name}` is not used when {param} = {shown}: remove the link or "
                        f"change `{param}`",
                        port=port.name,
                    )
                )
        # Required inputs and params.
        for port in ports.values():
            if not port.required or port.type == "exec" or (nid, port.name) in net.data_in:
                continue
            if _literal(node, port.name) is not None or port.default is not None:
                continue
            issues.append(
                new_issue(
                    "E_REQUIRED_EMPTY",
                    nid,
                    f"{net.name(nid)} attend `{port.name}` : relie un lien ou saisis une valeur",
                    f"{net.name(nid)} needs `{port.name}`: link it or type a value",
                    port=port.name,
                )
            )
        # Tokens and ${variables} of the texts the engine resolves.
        for pname, value in node.params.items():
            if pname in spec.raw or not isinstance(value, str):
                continue
            for token in resolver.tokens_in(value):
                if token.startswith("$"):
                    var = token[1:]
                    if var in names:
                        continue
                    hint = resolver.suggest_token(var, sorted(names))
                    shown, wanted = "${" + var + "}", ("${" + hint + "}" if hint else None)
                else:
                    if token in resolver.CONTEXT_KEYS or token.lower() in resolver.CONTEXT_KEYS:
                        continue
                    hint = resolver.suggest_token(token, resolver.CONTEXT_KEYS)
                    shown, wanted = "{" + token + "}", ("{" + hint + "}" if hint else None)
                fr = f"Token inconnu `{shown}`" + (f" : tu voulais `{wanted}` ?" if wanted else "")
                en = f"Unknown token `{shown}`" + (f": did you mean `{wanted}`?" if wanted else "")
                fix = (
                    new_fix("replace_token", node=nid, param=pname, token=shown, suggestion=wanted) if wanted else None
                )
                issues.append(new_issue("E_UNKNOWN_TOKEN", nid, fr, en, port=pname, fix=fix))
        _check_paths(net, nid, node, spec, ports, issues, env)
        _check_session(net, nid, node, spec, issues)


def _check_node_rules(net: Net, nid: str, node: Node, issues: list[Issue]) -> None:
    params = node.params
    every = params.get("every_s")
    # scene_opened polls a local DCC, not the share: 2 s minimum, no network warning (01 §9).
    local_poll = node.type == SCENE_OPENED
    minimum = MIN_SCENE_EVERY_S if local_poll else MIN_EVERY_S
    if isinstance(every, (int, float)) and not isinstance(every, bool):
        if every < minimum:
            issues.append(
                new_issue(
                    "E_PARAM_INVALID",
                    nid,
                    f"Frequence minimale : {minimum} secondes",
                    f"Minimum frequency: {minimum} seconds",
                    port="every_s",
                )
            )
        elif every < FAST_EVERY_S and not local_poll:
            issues.append(
                new_issue(
                    "W_SCAN_TOO_FAST",
                    nid,
                    f"Scan toutes les {every:g} s : charge reseau",
                    f"Scan every {every:g} s: network load",
                    port="every_s",
                    fix=new_fix("set_param", node=nid, param="every_s", value=30),
                )
            )
    # data.value ``type`` is checked by its choices (VALUE_TYPES), in check_nodes.
    if node.type == SCHEDULE:
        # Loaded at the call: the scheduler starts runs, and a run validates its flow.
        from flux_flows.services import scheduler  # noqa: PLC0415

        for pname in ("days", "time"):  # missed: checked by its choices
            problem = scheduler.schedule_param_error(pname, params.get(pname))
            if problem:
                issues.append(new_issue("E_PARAM_INVALID", nid, problem[0], problem[1], port=pname))
    if node.type == FOR_BEGIN and (nid, "step") not in net.data_in and params.get("step") in (0, 0.0, "0"):
        issues.append(new_issue("E_PARAM_INVALID", nid, "step ne peut pas valoir 0", "step cannot be 0", port="step"))
    if node.type == "data.flow_input":
        ident = str(params.get("id") or "")
        if ident and ident not in net.iface_types:
            issues.append(
                new_issue(
                    "E_PARAM_INVALID",
                    nid,
                    f"L'entree `{ident}` n'est pas dans l'interface du flow : ajoute-la (panneau du "
                    f"flow, rien de selectionne) ou choisis une entree existante",
                    f"Input `{ident}` is not in the flow interface: add it (flow panel, nothing "
                    f"selected) or pick an existing input",
                    port="id",
                )
            )
    if node.type in ("data.get_variable", "data.set_variable"):
        name = str(params.get("name") or "")
        if name and name not in net.var_types:
            issues.append(
                new_issue(
                    "E_PARAM_INVALID",
                    nid,
                    f"La variable `{name}` n'est pas declaree",
                    f"Variable `{name}` is not declared",
                    port="name",
                )
            )
    if node.type == "subflow.flow_output":
        ident = str(params.get("id") or "")
        if ident and ident not in {o.id for o in net.flow.interface.outputs}:
            issues.append(
                new_issue(
                    "E_PARAM_INVALID",
                    nid,
                    f"La sortie `{ident}` n'est pas dans l'interface du flow : ajoute-la (panneau du "
                    f"flow, Sorties) ou choisis une sortie existante",
                    f"Output `{ident}` is not in the flow interface: add it (flow panel, Outputs) or "
                    f"pick an existing output",
                    port="id",
                )
            )


def _absolute(text: str) -> bool:
    return PureWindowsPath(text).is_absolute() or text.startswith(("/", "\\\\"))


def _under(path: str, root: str | None) -> str | None:
    """Relative part of *path* under *root* (case-insensitive, either slash), else None."""
    if not root:
        return None
    p, r = path.replace("\\", "/").rstrip("/").lower(), root.replace("\\", "/").rstrip("/").lower()
    if p == r:
        return ""
    return path.replace("\\", "/")[len(r) + 1 :] if p.startswith(r + "/") else None


def _check_paths(
    net: Net, nid: str, node: Node, spec: NodeSpec, ports: Mapping[str, Port], issues: list[Issue], env: Env
) -> None:
    for pname, value in node.params.items():
        port = ports.get(pname)
        if port is None or port.type not in ("path", "dir") or not isinstance(value, str) or not value:
            continue
        head = _FLUX_HEAD_RE.match(value)
        if head:
            if not env.flux_root:
                continue
            text = env.flux_root.rstrip("/\\") + "/" + value[head.end() :].lstrip("/\\")
        elif not _absolute(value):
            continue  # relative, {project_path}/..., ${var}: resolved at run time
        else:
            text = value
            if _under(text, env.flux_root) is None:
                issues.append(
                    new_issue(
                        "W_ABSOLUTE_PATH",
                        nid,
                        f"Chemin absolu hors du pipe : pas portable ({value})",
                        f"Absolute path outside the pipe: not portable ({value})",
                        port=pname,
                    )
                )
                continue
        rel = _under(text, env.projects_dir)
        if spec.effect and env.project and rel:
            other = PurePosixPath(rel).parts[0] if rel else ""
            if other and other.lower() != env.project.lower():
                issues.append(
                    new_issue(
                        "W_OTHER_PROJECT",
                        nid,
                        f"Ecrit dans le projet `{other}`",
                        f"Writes into project `{other}`",
                        port=pname,
                    )
                )


def _check_session(net: Net, nid: str, node: Node, spec: NodeSpec, issues: list[Issue]) -> None:
    if flag_on(spec.licence, spec, node.params):
        issues.append(
            new_issue(
                "W_LICENCE",
                nid,
                f"{net.name(nid)} prend une licence pendant le run",
                f"{net.name(nid)} takes a licence during the run",
            )
        )
    if not spec.session:
        return
    soft = spec.session
    link = net.data_in.get((nid, "session"))
    if link is None:
        issues.append(
            new_issue(
                "E_NO_SESSION",
                nid,
                f"{net.name(nid)} a besoin d'une session {soft} : ajoute {soft.capitalize()}Instance",
                f"{net.name(nid)} needs a {soft} session: add {soft.capitalize()}Instance",
                port="session",
                fix=new_fix("add_instance", soft=soft, node=nid),
            )
        )
        return
    src, _ = split(link.from_)
    source = net.nodes.get(src)
    if (
        spec.live_only
        and source is not None
        and INSTANCE_RE.match(source.type)
        and source.params.get("mode") == "headless"
    ):
        issues.append(
            new_issue(
                "E_LIVE_ONLY",
                nid,
                f"{net.name(nid)} demande une session Live",
                f"{net.name(nid)} needs a Live session",
                port="session",
                fix=new_fix("set_instance_mode", node=src, mode="live_connect_or_open"),
            )
        )
