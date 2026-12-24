"""v1 YAML actions to v2 flows (01_ARCHITECTURE §15, ADR 0057).

On demand only, never at startup (several machines, no race), idempotent, the originals are never touched:

    backend/flux_actions/config/*.yml -> bricks/flux_flows/src/flux_flows/shipped/legacy_<name>.flow.yml
        dev script, run once and reviewed in the diff:  python -m flux_actions.migrate_v1 --shipped
    config/actions/*.yml -> team flows (config/extensions/flows/), v001, inactive, history "migrate"
        copies of a shipped action become legacy_<name>, actions created by the team keep their name
        (POST /flows/migrate {dry_run}, Team TD)
    config/nodes/*.py -> copied to config/extensions/nodes/ (inert for v2: no @flow_node)

Conversion: event.manual, then one node per command chained by exec in v1 order (steps by (index, name),
commands in file order). call_function -> flux.call_function, any other command -> flux.legacy_command. A v1
reference value {from: "step.cmd.key"} becomes a data link <producer>.<key> -> <consumer>.<param>: the ports
of these two nodes are dynamic, typed in params.ports (an output takes the type of the input that reads it).
Literals go to params, ask_user to the interface and a data.flow_input node. One column per step (320 px),
commands stacked inside it. legacy_* flows never activate (store.set_active).
"""

from __future__ import annotations

import argparse
import filecmp
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from flux_core import CommandBase, OutputRef, get_command, load_action
from flux_core.buffers import ActionBuffer, CommandBuffer, ParameterBuffer
from flux_flows.infrastructure import store
from flux_flows.core.model import LABEL_MAX, NAME_RE, RESERVED_NAMES, Flow, dump_flow, parse_flow

# Layout: one column per step (320 px, node width 240). Inside a column, each command then its
# data.flow_input feeders, stacked with the editor's node height (v1_adapter.ts).
COLUMN_WIDTH = 320
GAP = 28
HEADER_HEIGHT = 28
ROW_HEIGHT = 20
LEGACY_COMMAND = "flux.legacy_command"
CALL_FUNCTION = "flux.call_function"
_META_FIELDS = ("label", "tooltip", "hide", "prompt", "ask_user")
# v1 parameter type -> v2 port type.
_TYPES = {
    "str": "str",
    "text": "str",
    "select": "str",
    "path": "path",
    "bool": "bool",
    "int": "int",
    "float": "float",
    "dict": "dict",
    "list": "list[any]",
    "any": "any",
}
_INTERFACE_TYPES = {"str", "path", "bool", "int", "float", "list[str]"}


def v1_config_dir() -> Path:
    return Path(__file__).resolve().parent / "config"


def flow_name_for(v1_name: str, *, legacy: bool) -> str:
    return f"{store.LEGACY_PREFIX}{v1_name}" if legacy else v1_name


# -- one action ---------------------------------------------------------------


@dataclass
class _Graph:
    """The flow being built, filled one v1 command at a time. It starts on its event.manual node."""

    nodes: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {"n1": {"type": "event.manual", "pos": [0, 0], "params": {}}}
    )
    links: list[dict[str, str]] = field(default_factory=list[dict[str, str]])
    # "node.param" -> what the author changed from the command's declaration.
    origin_params: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    interface: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    node_of: dict[tuple[str, str], str] = field(default_factory=dict[tuple[str, str], str])
    # Data links wait for every node to exist: (node, param, type, reference).
    pending: list[tuple[str, str, str, OutputRef]] = field(default_factory=list[tuple[str, str, str, OutputRef]])
    columns: list[list[str]] = field(default_factory=lambda: [["n1"]])
    last_exec: str = "n1"
    command_count: int = 0
    input_count: int = 0


def convert_action(
    path: Path, *, flow_name: str, search_paths: list[Path] | None = None
) -> tuple[Flow | None, dict[str, Any]]:
    """One v1 action file to (Flow or None, report).

    Report keys: action, flow, nodes, unknown_commands, unresolved_links, error.
    """
    path = Path(path)
    report: dict[str, Any] = {
        "action": path.stem,
        "flow": flow_name,
        "nodes": 0,
        "unknown_commands": [],
        "unresolved_links": [],
        "error": None,
    }
    text = path.read_text(encoding="utf-8")
    raw: dict[str, Any] = yaml.safe_load(text) or {}

    report["unknown_commands"] = _unknown_commands(raw)
    if report["unknown_commands"]:
        report["error"] = "commandes v1 inconnues"
        return None, report
    try:
        action = load_action(path, search_paths)
    except Exception as exc:  # noqa: BLE001 - reported, never raised to the batch
        report["error"] = f"{type(exc).__name__}: {exc}"
        return None, report

    graph = _Graph()
    _add_commands(graph, action)
    report["unresolved_links"] = _link_data(graph)
    _place(graph)
    try:
        flow = parse_flow(_flow_document(graph, action, raw, text, flow_name))
    except Exception as exc:  # noqa: BLE001 - reported, never raised to the batch
        report["error"] = f"{type(exc).__name__}: {exc}"
        return None, report
    report["nodes"] = len(graph.nodes)
    return flow, report


def _unknown_commands(raw: dict[str, Any]) -> list[object]:
    """Command keys of the file that no registered command answers to."""
    unknown: list[object] = []
    steps: dict[str, dict[str, Any] | None] = raw.get("steps") or {}
    for step in steps.values():
        commands: dict[str, dict[str, Any] | None] = (step or {}).get("commands") or {}
        for command in commands.values():
            key: Any = (command or {}).get("command")
            try:
                get_command(key)
            except Exception:  # noqa: BLE001 - KeyError today; any lookup failure means unknown
                unknown.append(key)
    return unknown


def _add_commands(graph: _Graph, action: ActionBuffer) -> None:
    """One node per command, in run order, chained by exec links."""
    for step in action.ordered_steps():
        graph.columns.append([])
        for command_name, command in step.commands.items():
            graph.command_count += 1
            node_id = f"n{graph.command_count + 1}"
            graph.node_of[(step.name, command_name)] = node_id

            literals, in_ports, feeders = _read_parameters(graph, node_id, command_name, command)
            node_type, params = _node_of_command(command.command, literals)
            params["ports"] = {"inputs": in_ports, "outputs": {}}

            graph.nodes[node_id] = {"type": node_type, "params": params, "label": f"{step.name}.{command_name}"}
            graph.nodes.update(feeders)
            graph.columns[-1] += [node_id, *feeders]
            graph.links.append({"from": f"{graph.last_exec}.then", "to": f"{node_id}.exec"})
            graph.last_exec = node_id


def _read_parameters(
    graph: _Graph, node_id: str, command_name: str, command: CommandBuffer
) -> tuple[dict[str, Any], dict[str, str], dict[str, dict[str, Any]]]:
    """Sort a command's parameters: fixed values, input ports, and the feeder nodes of the asked ones."""
    command_cls = get_command(command.command)
    literals: dict[str, Any] = {}
    in_ports: dict[str, str] = {}
    feeders: dict[str, dict[str, Any]] = {}

    for name, param in command.parameters.items():
        default = _default_param(command_cls, command_name, name)
        port_type = _TYPES.get(param.type or "str", "any")

        meta: dict[str, Any] = {}
        for attribute in _META_FIELDS:
            if default is None or getattr(param, attribute) != getattr(default, attribute):
                meta[attribute] = getattr(param, attribute)
        if meta:
            graph.origin_params[f"{node_id}.{name}"] = meta

        value: object = param.value
        if isinstance(value, OutputRef):
            in_ports[name] = port_type
            graph.pending.append((node_id, name, port_type, value))
        elif param.ask_user:
            graph.input_count += 1
            input_id = f"{command_name}_{name}"[:40]
            graph.interface.append(
                {
                    "id": input_id,
                    "type": port_type if port_type in _INTERFACE_TYPES else "str",
                    "label": param.label or name,
                    "default": param.value,
                }
            )
            source = f"in{graph.input_count}"
            feeders[source] = {"type": "data.flow_input", "params": {"id": input_id}}
            in_ports[name] = port_type
            graph.links.append({"from": f"{source}.value", "to": f"{node_id}.{name}"})
        elif default is None or param.value != default.value:
            literals[name] = param.value
    return literals, in_ports, feeders


def _default_param(command_cls: type[CommandBase], command_name: str, param: str) -> ParameterBuffer | None:
    try:
        return command_cls.build_buffer(command_name, {}).parameters.get(param)
    except Exception:  # noqa: BLE001 - only used to tell authored values from defaults
        return None


def _node_of_command(command: str, literals: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """(node type, params) for one v1 command and its fixed values."""
    if command == "call_function":
        params: dict[str, Any] = {"function": literals.pop("function", None)}
        if literals:
            params["args"] = literals
        return CALL_FUNCTION, params

    params = {"command": command}
    if literals:
        params["params"] = literals
    return LEGACY_COMMAND, params


def _link_data(graph: _Graph) -> list[str]:
    """Turn the pending references into links. Returns those pointing at no earlier node."""
    unresolved: list[str] = []
    for node_id, name, port_type, reference in graph.pending:
        source = graph.node_of.get((reference.step, reference.command))
        if source is None or int(source[1:]) >= int(node_id[1:]):
            unresolved.append(f"{reference.step}.{reference.command}.{reference.key} -> {node_id}.{name}")
            graph.nodes[node_id]["params"]["ports"]["inputs"].pop(name, None)
            continue
        graph.nodes[source]["params"]["ports"]["outputs"].setdefault(reference.key, port_type)
        graph.links.append({"from": f"{source}.{reference.key}", "to": f"{node_id}.{name}"})
    return unresolved


def _place(graph: _Graph) -> None:
    for column, node_ids in enumerate(graph.columns):
        y = 0
        for node_id in node_ids:
            graph.nodes[node_id]["pos"] = [column * COLUMN_WIDTH, y]
            y += _height(graph.nodes[node_id]) + GAP


def _height(node: dict[str, Any]) -> int:
    # Same formula as nodeHeight (app/src/pages/flow_editor/v1_adapter.ts).
    ports = node.get("params", {}).get("ports")
    # Without ports there is one row: event.manual has then, data.flow_input has value.
    rows = 1 + max(len(ports["inputs"]), len(ports["outputs"])) if ports else 1
    return HEADER_HEIGHT + ROW_HEIGHT * rows + 8


def _flow_document(
    graph: _Graph, action: ActionBuffer, raw: dict[str, Any], text: str, flow_name: str
) -> dict[str, Any]:
    notes_text, description = _comments(text)
    notes: list[dict[str, Any]] = []
    if notes_text:
        notes.append({"id": "k1", "pos": [0, _height(graph.nodes["n1"]) + GAP], "text": notes_text})
    origin = {
        "kind": "v1",
        "name": action.name,
        "shelf": action.shelf,
        "thumbnail": action.thumbnail,
        "extends": raw.get("extends"),
        "params": graph.origin_params,
    }
    return {
        "flux_flow": 2,
        "name": flow_name,
        "label": f"{action.name} (v1)"[:LABEL_MAX],
        "description": description,
        "origin": origin,
        "interface": graph.interface,
        "nodes": graph.nodes,
        "links": graph.links,
        "notes": notes,
    }


def _comments(text: str) -> tuple[str, str]:
    """(notes, description): the comment lines of the file, the "FR:" block apart."""
    notes: list[str] = []
    french: list[str] = []
    in_french = False
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped.startswith("#"):
            if stripped:
                in_french = False
            continue
        line = stripped[1:].strip()
        if line == "FR:":
            in_french = True
            continue
        (french if in_french else notes).append(line)
    return "\n".join(notes).strip(), " ".join(filter(None, french)).strip()


# -- shipped (dev script) -----------------------------------------------------


def migrate_shipped(
    source: Path | None = None, dest: Path | None = None, *, write: bool = True
) -> list[dict[str, Any]]:
    """flux_actions/config/*.yml to shipped/legacy_<name>.flow.yml. Rewrites only on change."""
    # Imported here: registering the commands and locating Flows' folders is only needed to migrate.
    from flux_flows.infrastructure import locations  # noqa: PLC0415

    from flux_actions import commands as _commands  # noqa: F401, PLC0415  # pyright: ignore[reportUnusedImport]

    source = source or v1_config_dir()
    dest = dest or locations.shipped_dir()

    reports: list[dict[str, Any]] = []
    for path in sorted(Path(source).glob("*.yml")):
        flow, report = convert_action(path, flow_name=flow_name_for(path.stem, legacy=True))
        if flow is None:
            report["status"] = "failed"
            reports.append(report)
            continue

        target = Path(dest) / f"{flow.name}{store.SUFFIX}"
        text = dump_flow(flow)
        unchanged = target.is_file() and target.read_text(encoding="utf-8") == text
        report["status"] = "unchanged" if unchanged else "written"
        if write and not unchanged:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text.encode("utf-8"))
        reports.append(report)
    return reports


# -- team (POST /flows/migrate) -----------------------------------------------


def migrate_team_config(*, user: str, dry_run: bool = True) -> dict[str, Any]:
    """POST /flows/migrate: the real config/ folders (rights checked by the router)."""
    # Imported here: the team's folders and commands are only needed to migrate.
    from flux_flows.infrastructure import locations  # noqa: PLC0415

    from flux_actions import catalog  # noqa: PLC0415
    from flux_actions import commands as _commands  # noqa: F401, PLC0415  # pyright: ignore[reportUnusedImport]

    catalog.load_user_nodes()  # team commands used by config/actions
    shipped_names: list[str] = []
    for path in v1_config_dir().glob("*.yml"):
        shipped_names.append(path.stem)

    return migrate_team(
        {"team": locations.scope_dir("team")},
        actions_dir=catalog.actions_dir(),
        nodes_src=catalog.nodes_dir(),
        nodes_dst=locations.team_nodes_dir(),
        shipped_names=shipped_names,
        user=user,
        dry_run=dry_run,
    )


def migrate_team(
    roots: dict[str, Path | None],
    *,
    actions_dir: Path | None,
    nodes_src: Path | None,
    nodes_dst: Path | None,
    shipped_names: list[str],
    user: str,
    dry_run: bool = True,
) -> dict[str, Any]:
    """config/actions/*.yml to team flows. Returns the report.

    A team flow is never overwritten: an existing one is "unchanged" (same content) or "exists" (edited since).
    """
    files: list[Path] = []
    if actions_dir and Path(actions_dir).is_dir():
        files = sorted(Path(actions_dir).glob("*.yml"))

    actions: list[dict[str, Any]] = []
    for path in files:
        name = flow_name_for(path.stem, legacy=path.stem in shipped_names)
        if not NAME_RE.match(name) or name in RESERVED_NAMES:
            error = "nom de flow invalide ou reserve"
            actions.append({"action": path.stem, "flow": name, "status": "failed", "error": error})
            continue
        actions.append(_migrate_team_action(path, name, roots, user=user, dry_run=dry_run))

    return {"dry_run": dry_run, "actions": actions, "nodes": _copy_nodes(nodes_src, nodes_dst, dry_run)}


def _migrate_team_action(
    path: Path, name: str, roots: dict[str, Path | None], *, user: str, dry_run: bool
) -> dict[str, Any]:
    flow, report = convert_action(path, flow_name=name, search_paths=[path.parent, v1_config_dir()])
    if flow is None:
        report["status"] = "failed"
        return report

    team = roots.get("team")
    if team and store.working_file(Path(team), name).is_file():
        current = store.working_file(Path(team), name).read_text(encoding="utf-8")
        # The store's own canonical form, so a mere reformatting does not count as an edit.
        same = store._canonical(current) == dump_flow(flow)  # pyright: ignore[reportPrivateUsage]
        report["status"] = "unchanged" if same else "exists"
    elif dry_run:
        report["status"] = "would_write"
    else:
        note = f"migration v1 {path.stem}"
        store.save_flow(roots, "team", flow, user=user, note=note)
        created = store.increment_flow(roots, "team", name, user=user, note=note)["created"]
        entry = {"kind": "migrate", "user": user, "flow": name, "from": path.name, "version": created}
        store._history(roots, "team", entry)  # pyright: ignore[reportPrivateUsage]
        report["status"] = "written"
    return report


def _copy_nodes(source: Path | None, destination: Path | None, dry_run: bool) -> list[dict[str, str]]:
    copied: list[dict[str, str]] = []
    if source is None or destination is None or not source.is_dir():
        return copied
    for path in sorted(source.glob("*.py")):
        target = destination / path.name
        if target.is_file():
            status = "unchanged" if filecmp.cmp(path, target, shallow=False) else "conflict"
        else:
            status = "copied"
            if not dry_run:
                destination.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
        copied.append({"file": path.name, "status": status})
    return copied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dev script: v1 actions -> shipped legacy_* flows (01 §15).")
    parser.add_argument("--shipped", action="store_true", required=True)
    parser.add_argument("--check", action="store_true", help="report only, write nothing")
    args = parser.parse_args(argv)

    failed = False
    for report in migrate_shipped(write=not args.check):
        extra = f" error={report['error']}" if report["error"] else ""
        extra += f" unresolved={report['unresolved_links']}" if report["unresolved_links"] else ""
        line = f"{report['action']:<18} -> {report['flow']:<26} {report['status']:<9} nodes={report['nodes']}{extra}"
        sys.stdout.write(line + "\n")
        failed = failed or report["status"] == "failed"
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
