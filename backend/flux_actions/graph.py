"""Read-only node view of a YAML action, for the front (ADR 0008).

Turns one action's step / command tree into the {nodes, edges} graph the front renders with React Flow. It
never runs, writes or changes the YAML: the YAML stays the single source of truth, and the view is built from
the same ActionBuffer the engine uses, so there is no second parser to drift.

    node  one command (id "step.command"), with its parameters
    edge  an ORDER link (step to next step) or a DATA-FLOW link (a parameter wired from another command's
          output: value {from: ...})

Positions stay at (0, 0): the front runs an auto-layout (dagre). Every YAML of flux_actions/config is listed,
plus the actions the team made. One order edge per pair of consecutive steps: every command to every command
was a mesh.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from itertools import pairwise
from pathlib import Path
from typing import Any, cast

from flux_core import ActionQuery, OutputRef
from flux_core.buffers import ParameterBuffer, StepBuffer
from flux_core.registry import get_command

# Importing the commands package fills the registry before a YAML loads, as in the runner.
from flux_actions import commands as _commands  # noqa: F401  # pyright: ignore[reportUnusedImport]
from flux_actions import runner
from flux_actions.catalog import first_paragraph, load_user_nodes, returned_keys, team_actions

# The actions the runner launches. A graph is only ever asked by name, so the endpoint never builds a path
# from user input.
ACTION_FILES: dict[str, Path] = {
    "publish": runner.PUBLISH_ACTION,
    "publish_maya": runner.PUBLISH_MAYA_ACTION,
    "publish_houdini": runner.PUBLISH_HOUDINI_ACTION,
    "conform_texture": runner.CONFORM_TEXTURE_ACTION,
    "generate_proxy": runner.GENERATE_PROXY_ACTION,
}
CONFIG_DIR = runner.PUBLISH_ACTION.parent

# What a command writes besides its output keys, and what runs behind it without a YAML step (the publish
# hooks). Kept next to the view because the engine has no declaration for side effects: update it when
# publish_core or usd_publish_hooks change.
COMMAND_EFFECTS: dict[str, list[dict[str, str]]] = {
    "copy_publish": [
        {
            "kind": "output",
            "label": "Fichier vNNN",
            "detail": "version immuable, publish_layout.publish_into_layout (ADR 0017)",
        },
        {"kind": "output", "label": "LAST", "detail": "copie, .link ou pointeur USD derive de vNNN (ADR 0017)"},
        {"kind": "output", "label": "modif_logs.json", "detail": "modif_log.append_log (note de publish, historique)"},
        {"kind": "output", "label": "Activite", "detail": "features.activity.api.log_publish (fil Activity)"},
        {
            "kind": "hook",
            "label": "Proxy USD",
            "detail": "usd_publish_hooks : action generate_proxy si USD avec meshes, interrupteur proxy_usd",
        },
        {
            "kind": "hook",
            "label": "Controle USD (R3)",
            "detail": "validate.publish_check, avertissements dans modif_logs",
        },
        {
            "kind": "hook",
            "label": "Component (asset)",
            "detail": "component_auto.refresh_from_publish_folder (ADR 0019 / 0023)",
        },
        {
            "kind": "hook",
            "label": "Stage du shot",
            "detail": "shot_stage.refresh_from_publish_folder, departement de shot (ADR 0020)",
        },
    ],
    "houdini_export": [
        {
            "kind": "output",
            "label": "Fichier vNNN",
            "detail": "le ROP ecrit directement la version immuable (ADR 0017)",
        },
        {"kind": "output", "label": "LAST", "detail": "derive apres le cook ; sequence = .link"},
        {"kind": "output", "label": "modif_logs.json", "detail": "modif_log.append_log"},
        {"kind": "output", "label": "Activite", "detail": "features.activity.api.log_publish"},
    ],
    "conform_texture": [
        {
            "kind": "output",
            "label": "Textures .tx",
            "detail": "texture_conform.conform_set (Painter / Mari, interrupteur conform)",
        },
    ],
    "generate_proxy": [
        {"kind": "output", "label": "Layer proxy", "detail": "<source>.proxy.usda (purpose proxy)"},
    ],
}


def list_action_names() -> list[str]:
    """Return the action names a graph can be built for (shipped and team-made), sorted."""
    return sorted(set(_action_files()) | set(team_actions()))


def build_action_graph(name: str) -> dict[str, Any]:
    """Return the graph of the named action. Raises KeyError when *name* is not a known action."""
    load_user_nodes()
    shipped = _action_files().get(name)
    team = team_actions().get(name)
    source = team or shipped
    if source is None:
        raise KeyError(name)  # unknown action, handled by the caller

    ordered = ActionQuery.from_file(source).buffer.ordered_steps()
    notes = _yaml_notes(source)

    steps: list[dict[str, Any]] = []
    for step in ordered:
        note = "\n".join(notes.get(step.name, []))
        steps.append({"name": step.name, "index": step.index, "commands": list(step.commands), "note": note})

    return {
        "name": name,
        "nodes": _nodes(ordered, notes),
        "edges": _order_edges(ordered) + _data_edges(ordered),
        "steps": steps,
        "inputs": _runner_inputs(shipped) if shipped else [],
        # "equipe": edited copy in config/actions (shared). "flux": shipped YAML only.
        "origin": "equipe" if team else "flux",
        "has_default": shipped is not None,
        **_split_description(_header_comment(source)),
        "file": source.name,
    }


def _action_files() -> dict[str, Path]:
    """The known actions plus every other YAML of the config folder (by file stem)."""
    files = dict(ACTION_FILES)
    if CONFIG_DIR.is_dir():
        for path in sorted(CONFIG_DIR.glob("*.y*ml")):
            files.setdefault(path.stem, path)
    return files


# ── nodes and edges ──────────────────────────────────────────────────────────


def _nodes(ordered: list[StepBuffer], notes: dict[str, list[str]]) -> list[dict[str, Any]]:
    """One node per command."""
    nodes: list[dict[str, Any]] = []
    for step in ordered:
        for command_name, command in step.commands.items():
            node_id = _node_id(step.name, command_name)
            params: list[dict[str, Any]] = []
            for parameter in command.parameters.values():
                params.append(_param_view(parameter))

            data = {
                "label": command_name,
                "command": command.command,
                "step": step.name,
                "index": step.index,
                "status": command.status.value,
                "params": params,
                "outputs": _command_outputs(command.command),
                "effects": COMMAND_EFFECTS.get(command.command, []),
                "note": "\n".join(notes.get(node_id, [])),
                **_command_doc(command.command),
            }
            # The front runs the layout.
            nodes.append({"id": node_id, "position": {"x": 0, "y": 0}, "data": data})
    return nodes


def _order_edges(ordered: list[StepBuffer]) -> list[dict[str, Any]]:
    """One link per pair of consecutive steps, first command to first command."""
    firsts: list[str] = []
    for step in ordered:
        if step.commands:
            firsts.append(_node_id(step.name, next(iter(step.commands))))

    edges: list[dict[str, Any]] = []
    for source, target in pairwise(firsts):
        edges.append({"id": f"order:{source}->{target}", "source": source, "target": target, "kind": "order"})
    return edges


def _data_edges(ordered: list[StepBuffer]) -> list[dict[str, Any]]:
    """One link per parameter wired from another command's output."""
    edges: list[dict[str, Any]] = []
    for step in ordered:
        for command_name, command in step.commands.items():
            target = _node_id(step.name, command_name)
            for parameter in command.parameters.values():
                reference = parameter.value
                if not isinstance(reference, OutputRef):
                    continue
                source = _node_id(reference.step, reference.command)
                edges.append(
                    {
                        "id": f"data:{source}.{reference.key}->{target}.{parameter.name}",
                        "source": source,
                        "target": target,
                        "kind": "dataflow",
                        "label": f"{reference.key} -> {parameter.name}",
                    }
                )
    return edges


def _node_id(step_name: str, command_name: str) -> str:
    return f"{step_name}.{command_name}"


def _param_view(param: ParameterBuffer) -> dict[str, Any]:
    """A read-only view of one parameter. ``wired``: fed by another command's output, never typed by a user."""
    value: object = param.value
    wired = isinstance(value, OutputRef)
    if isinstance(value, OutputRef):
        value = value.serialize()
    return {
        "name": param.name,
        "type": param.type,
        "label": param.label if param.label is not None else param.name,
        "value": value,
        "wired": wired,
        "hide": param.hide,
        "tooltip": getattr(param, "tooltip", None) or "",
    }


# ── what the code and the YAML text say about a command ──────────────────────
# All read from source, never from a run: the view stays read only.


def _command_doc(key: str) -> dict[str, str]:
    """Docstring summary (English, and French when the command has one) and module of a command."""
    try:
        cls = get_command(key)
    except Exception:  # noqa: BLE001 - an unknown key shows without doc
        return {"doc": "", "doc_fr": "", "module": ""}
    doc = first_paragraph(inspect.getdoc(cls))
    return {"doc": doc, "doc_fr": getattr(cls, "doc_fr", "") or doc, "module": getattr(cls, "__module__", "")}


def _command_outputs(key: str) -> list[str]:
    """Output keys of a command, read from its source."""
    try:
        source = textwrap.dedent(inspect.getsource(get_command(key)))
    except Exception:  # noqa: BLE001 - unknown command, or no source (frozen build)
        return []
    return returned_keys(ast.parse(source))


def _runner_inputs(source: Path) -> list[dict[str, Any]]:
    """What the runner injects into this action at launch, read in runner.py.

    "context": keys of the ``context`` dict given to ActionQuery.from_file.
    "runtime": parameters set with query.set_parameter("step", "command", "parameter", ...).
    """
    try:
        tree = ast.parse(Path(runner.__file__).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return []

    inputs: list[dict[str, Any]] = []
    seen: set[tuple[str, object]] = set()
    for function in _functions_using(tree, source):
        for node in ast.walk(function):
            for key in _context_keys(node):
                if ("context", key) not in seen:
                    seen.add(("context", key))
                    inputs.append({"kind": "context", "name": key, "target": "", "function": function.name})

        for call in _calls_in(function):
            parts = _set_parameter_parts(call)
            if parts is None or ("runtime", parts) in seen:
                continue
            seen.add(("runtime", parts))
            step, command, parameter = parts
            target = _node_id(str(step), str(command))
            inputs.append({"kind": "runtime", "name": parameter, "target": target, "function": function.name})
    return inputs


def _functions_using(tree: ast.Module, source: Path) -> list[ast.FunctionDef]:
    """The runner functions that load this action, directly or through another one of them."""
    action_constants: set[str] = set()
    for name in dir(runner):
        if name.endswith("_ACTION") and getattr(runner, name) == source:
            action_constants.add(name)

    functions: list[ast.FunctionDef] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            functions.append(node)

    users: set[str] = set()
    for function in functions:
        for call in _calls_in(function):
            if _names_in(call.args) & action_constants:
                users.add(function.name)

    # One level of indirection: run_publish_action loads its YAML through _build_publish_query.
    indirect: set[str] = set()
    for function in functions:
        for call in _calls_in(function):
            if isinstance(call.func, ast.Name) and call.func.id in users:
                indirect.add(function.name)

    selected: list[ast.FunctionDef] = []
    for function in functions:
        if function.name in users | indirect:
            selected.append(function)
    return selected


def _calls_in(function: ast.FunctionDef) -> list[ast.Call]:
    calls: list[ast.Call] = []
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            calls.append(node)
    return calls


def _names_in(expressions: list[ast.expr]) -> set[str]:
    names: set[str] = set()
    for expression in expressions:
        if isinstance(expression, ast.Name):
            names.add(expression.id)
    return names


def _context_keys(node: ast.AST) -> list[object]:
    """The keys of a ``context = {...}`` assignment; nothing for any other node."""
    if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Dict):
        return []
    if "context" not in _names_in(node.targets):
        return []
    keys: list[object] = []
    for key in node.value.keys:
        if isinstance(key, ast.Constant):
            keys.append(cast("object", key.value))
    return keys


def _set_parameter_parts(call: ast.Call) -> tuple[object, object, object] | None:
    """(step, command, parameter) of a set_parameter call written with constants."""
    if not isinstance(call.func, ast.Attribute) or call.func.attr != "set_parameter" or len(call.args) < 3:
        return None
    parts: list[object] = []
    for argument in call.args[:3]:
        if isinstance(argument, ast.Constant):
            parts.append(cast("object", argument.value))
    if len(parts) != 3:
        return None
    return parts[0], parts[1], parts[2]


def _yaml_notes(path: Path) -> dict[str, list[str]]:
    """Comments written inside the YAML, by "step" or "step.command" (header excluded)."""
    notes: dict[str, list[str]] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return notes

    step = command = ""
    in_steps = False
    for raw in lines:
        body = raw.strip()
        if not body:
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if body.startswith("#"):
            if in_steps and step:
                owner = f"{step}.{command}" if command else step
                notes.setdefault(owner, []).append(body.lstrip("#").strip())
            continue

        # The indentation says what a key is: 0 a section, 2 a step, 6 a command.
        key = body.split(":", 1)[0].strip()
        if indent == 0:
            in_steps = key == "steps"
            step = command = ""
        elif in_steps and indent == 2:
            step, command = key, ""
        elif in_steps and indent == 6 and body.endswith(":") and step:
            command = key
    return notes


def _header_comment(path: Path) -> str:
    """The comment block at the top of a YAML (its description), without the ``#``."""
    lines: list[str] = []
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            if not raw.startswith("#"):
                if lines:
                    break
                continue
            lines.append(raw[1:].strip())
    except OSError:
        return ""
    return "\n".join(lines).strip()


def _split_description(text: str) -> dict[str, str]:
    """Header comment to English and French descriptions: the French text follows a "FR:" line."""
    english, separator, french = text.partition("\nFR:")
    english, french = english.strip(), french.strip()
    return {"description": english, "description_fr": french if separator else english}
