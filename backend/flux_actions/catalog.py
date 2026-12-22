"""The node catalogue of the action editor and the actions the team edits (ADR 0039 / 0040).

list_commands()        every registered command (built-in and the team's own nodes)
list_functions()       every public function of backend/features, core, dcc, read with ast (nothing
                       imported): a "call_function" node each
load_user_nodes()      imports <FLUX_ROOT>/CONFIG/nodes/*.py (the team's nodes)
save_user_node()       writes one of those files, then loads it
resolve_action_file()  CONFIG/actions/<name>.yml when the team edited the action
save_action()          validates then writes CONFIG/actions/<name>.yml (with backup and history)
reset_action()         removes the team copy: back to the shipped YAML

Everything the team edits lives under FLUX_ROOT/CONFIG, shared by every workstation; the YAML shipped with
FLUX (flux_actions/config) is never written.
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import json
import re
import sys
import textwrap
import time
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from flux_core import CommandBase
from flux_core.registry import all_commands

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCAN_PACKAGES = ("features", "core", "dcc", "flux_naming")
# Scanned packages that left backend/ for a brick: their folder is found on the path.
BRICK_PACKAGES = ("flux_naming",)
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
FUNCTIONS_CACHE_SECONDS = 60

# Functions put first in the palette ("utiles"): the pipeline helpers a brick needs most.
USEFUL_FUNCTIONS = (
    "core.paths:get_project_path",
    "core.paths:get_projects_dir",
    "core.paths:get_flux_root",
    "core.paths:is_subpath",
    "core.tokens_store:load_tokens",
    "flux_naming.naming:get_base_name",
    "core.publish_store.resolve:resolve_publish_path",
    "features.publisher.api:resolve_publish_filename",
    "core.publish_store.publish_layout:flat_version_path",
    "core.publish_store.modif_log:read_logs",
    "core.publish_store.modif_log:get_logs_for_file",
    "core.publish_store.modif_log:append_log",
    "features.publisher.api:publish_notes",
    "features.usd.proxy:generate_proxy",
    "features.publisher.api:conform_set",
    "features.production.api:resolve_entity_rel",
    "features.production.api:archive_folder",
    "features.activity.api:log_event",
    "features.importer.api:list_folders",
    "features.importer.api:list_files_immediate",
    "features.usd_assembler.component_auto:refresh_from_publish_folder",
    "features.usd_assembler.shot_stage:refresh_from_publish_folder",
    "core.dcc_identity:running_pids",
)

# How an annotation text maps to a parameter type: the first match wins.
ANNOTATION_KINDS = (
    (r"\bbool\b", "bool"),
    (r"\bint\b", "int"),
    (r"\bfloat\b", "float"),
    (r"\bPath\b", "path"),
    (r"\b(list|List|tuple|Tuple|Iterable)\b", "list"),
    (r"\b(dict|Dict|Mapping)\b", "dict"),
    (r"\bstr\b", "str"),
)

NODE_TEMPLATE = '''# {name}.py - FLUX node written by the team (CONFIG/nodes).
#
# A node = a class with typed parameters (its inputs) and a run() that returns a dict
# (its outputs, usable by later nodes as {{from: "step.node.key"}}).

from flux_core import CommandBase, register


@register("{name}")
class Node(CommandBase):
    """What this node does, in one sentence (shown in the graph)."""

    parameters = {{
        "text": {{"type": "str", "label": "Texte"}},
    }}

    async def run(self, parameters, action_query, logger):
        text = parameters.get("text") or ""
        logger.info("{name}: %s", text)
        return {{"result": text}}
'''

# Team node files already imported (path -> modification time) and those that failed (file -> error).
_loaded: dict[Path, float] = {}
_node_errors: dict[str, str] = {}
# (time of the scan, functions found): reading every source file again on each request is slow.
_functions_cache: tuple[float, list[dict[str, Any]]] | None = None


# ── paths ─────────────────────────────────────────────────────────────────────


def actions_dir() -> Path | None:
    base = _config_dir()
    return base / "actions" if base else None


def nodes_dir() -> Path | None:
    base = _config_dir()
    return base / "nodes" if base else None


def _config_dir() -> Path | None:
    try:
        from core.paths import get_config_dir  # noqa: PLC0415  no FLUX_ROOT yet must not break the import

        return get_config_dir()
    except Exception:  # noqa: BLE001 - no FLUX_ROOT yet (first launch)
        return None


# ── team nodes ────────────────────────────────────────────────────────────────


def load_user_nodes() -> dict[str, str]:
    """Import every CONFIG/nodes/*.py not loaded yet (or changed). Returns {file: error}."""
    folder = nodes_dir()
    if not folder or not folder.is_dir():
        return {}

    for path in sorted(folder.glob("*.py")):
        try:
            modified = path.stat().st_mtime
        except OSError:
            continue
        if _loaded.get(path) == modified:
            continue

        _import_node_file(path)
        _loaded[path] = modified

    return dict(_node_errors)


def _import_node_file(path: Path) -> None:
    """Run one team node file, keeping its error instead of raising it."""
    module_name = f"flux_user_nodes.{path.stem}"
    try:
        spec = importlib.util.spec_from_file_location(module_name, path)
        module = importlib.util.module_from_spec(spec)  # pyright: ignore[reportArgumentType]
        sys.modules[module_name] = module
        spec.loader.exec_module(module)  # pyright: ignore[reportOptionalMemberAccess]
        _node_errors.pop(path.name, None)
    except Exception as exc:  # noqa: BLE001 - a broken team node never breaks FLUX
        _node_errors[path.name] = f"{type(exc).__name__}: {exc}"


def save_user_node(name: str, code: str) -> dict[str, Any]:
    """Write CONFIG/nodes/<name>.py (compiled first) and load it."""
    if not NAME_RE.match(name):
        raise ValueError("nom de node : minuscules, chiffres et _ (2 a 41 caracteres)")
    compile(code, f"{name}.py", "exec")  # a SyntaxError goes to the caller

    folder = nodes_dir()
    if folder is None:
        raise ValueError("dossier FLUX (CONFIG) introuvable")
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / f"{name}.py"
    if path.exists():
        _backup(path)
    path.write_text(code, encoding="utf-8")
    _history({"kind": "node", "name": name})

    errors = load_user_nodes()
    return {"path": str(path), "error": errors.get(path.name, "")}


def node_template(name: str) -> str:
    return NODE_TEMPLATE.format(name=name or "mon_node")


# ── catalogue ─────────────────────────────────────────────────────────────────


def list_commands() -> list[dict[str, Any]]:
    """Every registered command: key, doc, parameters (defaults), outputs, origin."""
    # Imported here: the commands import feature code, which the catalogue must not load on its own.
    from flux_actions import commands as _commands  # noqa: F401, PLC0415  # pyright: ignore[reportUnusedImport]

    load_user_nodes()
    listed: list[dict[str, Any]] = []
    for key, registered in sorted(all_commands()):
        cls = cast("type[CommandBase]", registered)
        try:
            outputs = returned_keys(ast.parse(textwrap.dedent(inspect.getsource(cls))))
        except (OSError, TypeError, SyntaxError):
            outputs = []

        doc = first_paragraph(inspect.getdoc(cls))
        params: list[dict[str, Any]] = []
        for name, spec in cls.merged_parameters().items():
            params.append(_parameter_entry(name, spec))

        listed.append(
            {
                "key": key,
                "doc": doc,
                "doc_fr": getattr(cls, "doc_fr", "") or doc,
                "params": params,
                "outputs": outputs,
                "origin": "equipe" if cls.__module__.startswith("flux_user_nodes.") else "flux",
                "module": cls.__module__,
            }
        )
    return listed


def _parameter_entry(name: str, spec: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "type": spec.get("type", "str"),
        "value": spec.get("value"),
        "label": spec.get("label") or name,
        "hide": bool(spec.get("hide")),
        "tooltip": spec.get("tooltip") or "",
    }


def first_paragraph(doc: str | None) -> str:
    """The summary of a docstring, as shown under a node."""
    return (doc or "").split("\n\n", 1)[0].strip()


def returned_keys(tree: ast.AST) -> list[str]:
    """The keys of the dict literals returned in *tree*: the outputs of a command or a function."""
    keys: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Return) or not isinstance(node.value, ast.Dict):
            continue
        for key in node.value.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str) and key.value not in keys:
                keys.append(key.value)
    return keys


def list_functions() -> list[dict[str, Any]]:
    """Public top-level functions of the backend packages (ast only, cached for a minute)."""
    global _functions_cache
    if _functions_cache and time.monotonic() - _functions_cache[0] < FUNCTIONS_CACHE_SECONDS:
        return _functions_cache[1]

    found: list[dict[str, Any]] = []
    for package in SCAN_PACKAGES:
        root = _package_folder(package)
        for path in sorted(root.rglob("*.py")):
            found.extend(_functions_of_file(path, root))

    found.sort(key=lambda function: (not function["useful"], function["id"]))
    _functions_cache = (time.monotonic(), found)
    return found


def _functions_of_file(path: Path, root: Path) -> list[dict[str, Any]]:
    """The palette entries of one source file; none for a private or test file."""
    relative = path.relative_to(root.parent).with_suffix("")
    for part in relative.parts[1:]:
        if part.startswith(("_", "test")) or part == "__pycache__":
            return []

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # old escape sequences in docstrings
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []

    module = ".".join(relative.parts)
    entries: list[dict[str, Any]] = []
    for function in tree.body:
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)) or function.name.startswith("_"):
            continue
        if _is_http_route(function):
            continue

        function_id = f"{module}:{function.name}"
        entries.append(
            {
                "id": function_id,
                "module": module,
                "name": function.name,
                "useful": function_id in USEFUL_FUNCTIONS,
                "args": _arguments_of(function.args),
                "doc": first_paragraph(ast.get_docstring(function)),
                "outputs": returned_keys(function) or ["result"],
            }
        )
    return entries


def _is_http_route(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """True under @router or @router.get(...): an HTTP route is not a pipeline function."""
    for decorator in function.decorator_list:
        if isinstance(decorator, ast.Name) and decorator.id == "router":
            return True
        if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
            continue
        owner = decorator.func.value
        if isinstance(owner, ast.Name) and owner.id == "router":
            return True
    return False


def _arguments_of(arguments: ast.arguments) -> list[dict[str, Any]]:
    """One entry per named argument of a function, with its default when it is a literal."""
    positional = arguments.posonlyargs + arguments.args
    # ast keeps only the last defaults: pad the front so each argument lines up with its own.
    padding: list[ast.expr | None] = [None] * (len(positional) - len(arguments.defaults))
    defaults = padding + list(arguments.defaults)

    entries: list[dict[str, Any]] = []
    for argument, default in zip(positional, defaults, strict=False):
        if argument.arg not in ("self", "cls"):
            entries.append(_argument_entry(argument, default))

    for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=False):
        entries.append(_argument_entry(argument, default))
    return entries


def _argument_entry(argument: ast.arg, default: ast.expr | None) -> dict[str, Any]:
    return {
        "name": argument.arg,
        "type": _type_of(argument.annotation),
        "value": _literal(default),
        "required": default is None,
    }


def _type_of(annotation: ast.expr | None) -> str:
    text = ast.unparse(annotation) if annotation is not None else ""
    for pattern, kind in ANNOTATION_KINDS:
        if re.search(pattern, text):
            return kind
    return "any"


def _literal(node: ast.expr | None) -> object:
    if node is None:
        return None
    try:
        value = ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError):
        return None
    if isinstance(value, (str, int, float, bool, list, dict)):
        return cast("object", value)
    return None


def _package_folder(package: str) -> Path:
    """Folder of a scanned package: in backend/, or where a brick package is found (without importing it)."""
    if package not in BRICK_PACKAGES:
        return BACKEND_DIR / package
    spec = importlib.util.find_spec(package)
    if spec is None or spec.origin is None:
        return BACKEND_DIR / package
    return Path(spec.origin).parent


# ── team copies of the actions ─────────────────────────────────────────────────


def resolve_action_file(default: Path) -> Path:
    """CONFIG/actions/<stem>.yml when the team edited this action, else the shipped file."""
    load_user_nodes()
    folder = actions_dir()
    if folder is not None:
        team = folder / f"{Path(default).stem}.yml"
        if team.is_file():
            return team
    return Path(default)


def team_actions() -> dict[str, Path]:
    folder = actions_dir()
    if folder is None or not folder.is_dir():
        return {}
    actions: dict[str, Path] = {}
    for path in sorted(folder.glob("*.yml")):
        actions[path.stem] = path
    return actions


def validate_action(doc: dict[str, Any]) -> None:
    """Schema, known commands, links only toward an earlier step (ValueError otherwise)."""
    # Imported here: yaml and the loader are only needed to save an action.
    import yaml  # noqa: PLC0415
    from flux_core.loader import _validate, build_action_buffer  # noqa: PLC0415  # pyright: ignore[reportPrivateUsage]

    if not NAME_RE.match(str(doc.get("name", ""))):
        raise ValueError("nom d'action : minuscules, chiffres et _")
    _check_links(doc.get("steps", []))

    raw = yaml.safe_load(render_action_yaml(doc))
    build_action_buffer(_validate(raw))


def _check_links(steps: list[dict[str, Any]]) -> None:
    """A value taken {from: "step.command.key"} must name a command of an earlier step."""
    index_of: dict[str, int] = {}
    commands_of: dict[str, set[str]] = {}
    for step in steps:
        index_of[step["name"]] = int(step.get("index", 0))
        commands_of[step["name"]] = set()
        for command in step.get("commands", []):
            commands_of[step["name"]].add(command["name"])

    for step in steps:
        for command in step.get("commands", []):
            parameters: dict[str, object] = command.get("parameters") or {}
            for parameter, value in parameters.items():
                if not isinstance(value, dict):
                    continue
                link = cast("dict[str, object]", value)
                if set(link) != {"from"}:
                    continue

                where = f"{step['name']}.{command['name']}.{parameter}"
                parts = str(link["from"]).split(".")
                if len(parts) != 3 or parts[1] not in commands_of.get(parts[0], set()):
                    raise ValueError(f"{where} : lien vers {link['from']} introuvable")
                if index_of[parts[0]] >= int(step.get("index", 0)):
                    raise ValueError(f"{where} : un lien vient d'une etape precedente")


def render_action_yaml(doc: dict[str, Any]) -> str:
    """Our own emitter for the action schema: readable, keeps notes as comments."""
    description = doc.get("description", "")
    if doc.get("description_fr") and doc.get("description_fr") != description:
        description = f"{description}\n\nFR:\n{doc['description_fr']}"

    lines = _comment(description, 0)
    if lines:
        lines.append("")
    lines += [f"name: {doc['name']}", "", "steps:"]

    for step in sorted(doc.get("steps", []), key=lambda item: item.get("index", 0)):
        lines += ["", f"  {step['name']}:"]
        lines += _comment(step.get("note", ""), 4)
        lines += [f"    index: {int(step.get('index', 0))}", "    commands:"]
        for command in step.get("commands", []):
            lines += _render_command(command)
    return "\n".join(lines) + "\n"


def _render_command(command: dict[str, Any]) -> list[str]:
    """The YAML lines of one command of a step; empty values are left to their default."""
    lines = [f"      {command['name']}:", f"        command: {command['command']}"]
    lines += _comment(command.get("note", ""), 8)

    parameters: dict[str, object] = {}
    given: dict[str, object] = command.get("parameters") or {}
    for name, value in given.items():
        if value is not None:
            parameters[name] = value
    if not parameters:
        return lines

    lines.append("        parameters:")
    for name, value in parameters.items():
        lines.append(f"          {name}:")
        if command["command"] == "call_function" and name != "function":
            # A function argument is passed as is: the function coerces it.
            lines.append("            type: any")
        lines.append(f"            value: {json.dumps(value, ensure_ascii=False)}")
    return lines


def _comment(text: str, indent: int) -> list[str]:
    padding = " " * indent
    lines: list[str] = []
    for line in (text or "").splitlines():
        lines.append(f"{padding}# {line}".rstrip())
    return lines


def save_action(doc: dict[str, Any]) -> dict[str, Any]:
    """Validate, back up the previous team copy, write CONFIG/actions/<name>.yml."""
    # Imported here: validating needs every command registered.
    from flux_actions import commands as _commands  # noqa: F401, PLC0415  # pyright: ignore[reportUnusedImport]

    load_user_nodes()
    validate_action(doc)

    folder = actions_dir()
    if folder is None:
        raise ValueError("dossier FLUX (CONFIG) introuvable")
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / f"{doc['name']}.yml"
    if path.exists():
        _backup(path)
    path.write_text(render_action_yaml(doc), encoding="utf-8")

    command_count = 0
    for step in doc.get("steps", []):
        command_count += len(step.get("commands", []))
    _history({"kind": "save", "action": doc["name"], "commands": command_count})
    return {"path": str(path)}


def reset_action(name: str) -> bool:
    """Remove the team copy (backed up first): the shipped YAML is used again."""
    folder = actions_dir()
    path = folder / f"{name}.yml" if folder else None
    if not path or not path.is_file() or not NAME_RE.match(name):
        return False
    _backup(path)
    path.unlink()
    _history({"kind": "reset", "action": name})
    return True


# ── trace of the team's edits ──────────────────────────────────────────────────


def _backup(path: Path) -> None:
    destination = path.parent / "_backup"
    destination.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    (destination / f"{path.name}.bak-{stamp}").write_bytes(path.read_bytes())


def _history(entry: dict[str, Any]) -> None:
    folder = actions_dir()
    if folder is None:
        return
    try:
        from core import config  # noqa: PLC0415  no FLUX config must not block the edit

        user = config.get_current_user() or "unknown"
    except Exception:  # noqa: BLE001 - the history line is worth keeping without a name
        user = "unknown"

    folder.mkdir(parents=True, exist_ok=True)
    line = {"at": datetime.now().isoformat(timespec="seconds"), "user": user, **entry}
    with open(folder / "history.jsonl", "a", encoding="utf-8") as history:
        history.write(json.dumps(line, ensure_ascii=False) + "\n")
