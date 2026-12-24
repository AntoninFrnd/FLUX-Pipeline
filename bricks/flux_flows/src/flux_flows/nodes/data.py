"""Nodes that give a value (02_NODES §3).

Pure except set_variable. Variables are local to a run: the engine owns them, casts a written
value to the declared type and counts the writes. python_value reads a module with ast and never
executes it. template keeps its ``text`` raw and resolves it itself, with ``values`` as extra {keys}.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any, cast

from flux_flows.nodes.common import as_path
from flux_flows.nodes.contract import NodeContext, NodeError, Value, Values
from flux_flows.nodes.registry import flow_node, port
from flux_flows.core.ports import plugged_ports
from flux_flows.core.publish_records import PUBLISH_INFO_KEYS
from flux_flows.core.publish_records import publish_infos as build_infos

VALUE_TYPES = ("str", "int", "float", "bool", "list", "dict", "pattern")
PATH_RELATIVE_TO = ("project", "absolute")
_TRUE = ("1", "true", "yes", "oui", "on")
_FALSE = ("0", "false", "no", "non", "off", "")


def cast_literal(kind: str, value: Value) -> Value:
    """Cast a literal typed in Params. Raises NodeError with a readable message."""
    try:
        if value is None:
            return None
        if kind in ("str", "pattern", "path", "dir"):
            return value if isinstance(value, str) else str(value)
        if kind == "int":
            if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
                raise ValueError
            return int(value)
        if kind == "float":
            if isinstance(value, bool):
                raise ValueError
            return float(value)
        if kind == "bool":
            if isinstance(value, bool):
                return value
            text = str(value).strip().lower()
            if text in _TRUE or text in _FALSE:
                return text in _TRUE
            raise ValueError
        if kind == "list" or kind.startswith("list["):
            if not isinstance(value, (list, tuple)):
                raise ValueError
            return list(cast("list[Value]", value))
        if kind == "dict":
            if not isinstance(value, dict):
                raise ValueError
            return dict(cast("Values", value))
    except (TypeError, ValueError):
        raise NodeError(f"La valeur {value!r} n'est pas du type {kind}") from None
    return value


@flow_node(
    "data.value",
    "Value",
    icon="Hash",
    outputs=[port("value", "any", "La valeur saisie", "The typed value", 3)],
    params=[
        port("type", "str", "Type de la valeur", "Value type", "int", default="str", choices=VALUE_TYPES),
        port("value", "any", "Valeur", "Value", 3),
    ],
    shelf=10,
    aliases=["constante", "const", "nombre", "texte"],
    doc_fr="Une valeur fixe : texte, nombre, booléen, liste, dictionnaire ou motif.",
    doc_en="A fixed value: text, number, boolean, list, dict or pattern.",
)
async def value(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    kind = params.get("type") or "str"
    if kind not in VALUE_TYPES:
        raise NodeError(f"Type inconnu '{kind}' (attendu : {', '.join(VALUE_TYPES)})")
    return {"value": cast_literal(kind, params.get("value"))}


@flow_node(
    "data.get_variable",
    "GetVariable",
    icon="Variable",
    outputs=[port("value", "any", "Valeur courante de la variable", "Current value of the variable")],
    params=[port("name", "str", "Variable déclarée du flow", "Declared flow variable", "copied", required=True)],
    shelf=11,
    aliases=["variable", "lire"],
    doc_fr="Lit une variable du flow (locale au run).",
    doc_en="Reads a flow variable (local to the run).",
)
async def get_variable(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    return {"value": ctx.get_variable(params.get("name") or "")}


@flow_node(
    "data.set_variable",
    "SetVariable",
    icon="PenLine",
    inputs=[
        port("exec", "exec", required=True),
        port("value", "any", "Nouvelle valeur", "New value", 1, required=True),
    ],
    outputs=[
        port("then", "exec"),
        port("on_error", "exec"),
        port("value", "any", "Valeur écrite (après conversion)", "Written value (converted)"),
    ],
    params=[port("name", "str", "Variable déclarée du flow", "Declared flow variable", "copied", required=True)],
    shelf=12,
    aliases=["variable", "ecrire", "assigner"],
    doc_fr="Écrit une variable du flow, convertie selon son type.",
    doc_en="Writes a flow variable, converted to its type.",
)
async def set_variable(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    written = ctx.set_variable(params.get("name") or "", inputs.get("value"))
    ctx.log(f"variable {params.get('name')} = {written!r}")
    return {"value": written}


@flow_node(
    "data.flow_input",
    "FlowInput",
    icon="LogIn",
    outputs=[
        port(
            "value",
            "any",
            "La valeur remplie pour cette entree (sinon son défaut dans l'interface)",
            "The value filled in for this input (else its interface default)",
        )
    ],
    params=[
        port(
            "id",
            "str",
            "Quelle entree de l'interface du flow lire (menu : les entrees déclarées dans le "
            "panneau du flow, rien de sélectionné)",
            "Which flow interface input to read (menu: the inputs declared in the flow panel, nothing selected)",
            "dest_folder",
            required=True,
        )
    ],
    shelf=13,
    aliases=["parametre", "interface", "entree", "input", "formulaire"],
    doc_fr="Un paramètre que l'utilisateur remplit avant de lancer le flow (formulaire du Run, champ d'une page "
    "TOOL, ou valeur passée par le FlowCall qui appelle ce flow). Le node donne cette valeur au graphe.",
    doc_en="A parameter the user fills in before starting the flow (Run form, field of a TOOL page, or value "
    "passed by the FlowCall that calls this flow). The node hands that value to the graph.",
)
async def flow_input(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    ident = params.get("id") or ""
    if ident not in ctx.interface:
        raise NodeError(f"Le paramètre `{ident}` n'est pas dans l'interface du flow")
    value = ctx.interface[ident]
    if ctx.interface_types.get(ident) in ("path", "dir") and isinstance(value, str):
        value = ctx.resolve(value, path_field=True)  # a "$FLUX/DAILY" default is a typed literal
    return {"value": value}


# -- P3 -----------------------------------------------------------------------------


def _posix(path: object) -> str:
    return str(path).replace("\\", "/")


def _outside_pipe(path: Path) -> bool:
    try:
        root = plugged_ports().folders.root()
        if root is None:
            return False
        path.resolve().relative_to(Path(root).resolve())
        return False
    except ValueError:
        return True
    except OSError:
        return False


@flow_node(
    "data.path",
    "Path",
    icon="Route",
    outputs=[
        port("path", "path", "Chemin résolu", "Resolved path", "D:/FLUX/DAILY/IN"),
        port(
            "dir",
            "dir",
            "Le même chemin si c'est un dossier existant, sinon vide",
            "The same path when it is an existing folder, else empty",
            "D:/FLUX/DAILY/IN",
        ),
    ],
    params=[
        port(
            "value",
            "path",
            "Chemin ($FLUX/..., {project_path}/..., relatif au projet)",
            "Path ($FLUX/..., {project_path}/..., relative to the project)",
            "$FLUX/DAILY/IN",
            required=True,
            wirable=False,
        ),
        port(
            "relative_to",
            "str",
            "project (un chemin relatif part du projet) ou absolute",
            "project (a relative path starts at the project) or absolute",
            "project",
            default="project",
            choices=PATH_RELATIVE_TO,
            wirable=False,
        ),
    ],
    shelf=14,
    aliases=["chemin", "dossier", "fichier"],
    doc_fr="Un chemin fixe (constante, pas d'entree) ; accepte $FLUX, {token} et ${variable}.",
    doc_en="A fixed path (a constant, no input); accepts $FLUX, {token} and ${variable}.",
)
def path_(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    text = params.get("value")
    if params.get("relative_to", "project") == "absolute" and not Path(str(text or "")).is_absolute():
        raise NodeError(f"Chemin absolu attendu, reçu {text!r}")
    path = as_path(ctx, text)
    if _outside_pipe(path):
        ctx.log(f"W_ABSOLUTE_PATH : {path} est hors du pipe FLUX", "warn")
    return {"path": _posix(path), "dir": _posix(path) if path.is_dir() else ""}


def _module_value(source: str, name: str) -> tuple[bool, Any]:
    """Value of the last top level ``name = <literal>`` of *source*, never executed."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise NodeError(f"Fichier Python illisible : {exc.msg} (ligne {exc.lineno})") from None
    found, value = False, None
    for stmt in tree.body:
        targets: list[ast.expr] = []
        node: ast.expr | None = None
        if isinstance(stmt, ast.Assign):
            targets, node = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            targets, node = [stmt.target], stmt.value
        if node and _assigns(targets, name):
            try:
                value, found = ast.literal_eval(node), True
            except ValueError:
                raise NodeError(
                    f"`{name}` n'est pas une valeur simple (texte, nombre, liste, dict) : "
                    "le fichier n'est jamais exécuté"
                ) from None
    return found, value


def _assigns(targets: list[ast.expr], name: str) -> bool:
    """Is *name* one of the plain names assigned to?"""
    plain = [target.id for target in targets if isinstance(target, ast.Name)]
    return name in plain


@flow_node(
    "data.python_value",
    "PythonValue",
    icon="FileCode",
    outputs=[port("value", "any", "Valeur de la variable", "Variable value", ["maya", "houdini"])],
    params=[
        port("file", "path", "Fichier .py", ".py file", "$FLUX/config/extensions/values.py", required=True),
        port("name", "str", "Variable du module", "Module variable", "SOFTS", required=True),
    ],
    shelf=15,
    aliases=["python", "variable", "config"],
    doc_fr="Lit une variable d'un fichier Python sans l'exécuter (valeurs simples seulement).",
    doc_en="Reads a variable of a Python file without running it (plain values only).",
)
def python_value(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    path, name = as_path(ctx, params.get("file"), "file"), str(params.get("name") or "")
    if not name.isidentifier():
        raise NodeError(f"Nom de variable invalide {name!r}", code="E_PARAM_INVALID")
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise NodeError(f"Fichier illisible {path} : {exc}") from None
    found, value = _module_value(source, name)
    if not found:
        raise NodeError(f"`{name}` n'est pas defini dans {path.name}")
    return {"value": value}


_KEY_PART = re.compile(r"([^.\[\]]+)|\[(-?\d+)\]")


def _walk(data: Value, key: str) -> tuple[bool, Any]:
    pos = 0
    for m in _KEY_PART.finditer(key):
        if m.start() != pos and key[pos : m.start()] != ".":
            raise NodeError(f"Clé invalide `{key}` (ex. a.b[0].c)", code="E_PARAM_INVALID")
        pos = m.end()
        if m.group(1) is not None:
            if not isinstance(data, dict) or m.group(1) not in data:
                return False, None
            data = cast("Values", data)[m.group(1)]
        else:
            idx = int(m.group(2))
            rows = cast("list[Value]", data) if isinstance(data, list) else []
            if not -len(rows) <= idx < len(rows):
                return False, None
            data = rows[idx]
    if pos != len(key):
        raise NodeError(f"Clé invalide `{key}` (ex. a.b[0].c)", code="E_PARAM_INVALID")
    return True, data


@flow_node(
    "data.json_value",
    "JsonValue",
    icon="Braces",
    inputs=[port("json", "dict", "Données (sinon le fichier)", "Data (else the file)")],
    outputs=[
        port("value", "any", "Valeur trouvée", "Value found", "v002"),
        port("found", "bool", "Vrai si la clé existe", "True when the key exists", True),
    ],
    params=[
        port(
            "file",
            "path",
            "Fichier .json (si json n'est pas relié)",
            ".json file (when json is not linked)",
            "$FLUX/config/settings.json",
        ),
        port("key", "str", "Chemin pointe a.b[0].c", "Dotted path a.b[0].c", "shots[0].name", required=True),
        port("default", "any", "Valeur si la clé manque", "Value when the key is missing"),
    ],
    shelf=16,
    aliases=["json", "cle", "lire"],
    doc_fr="Lit une valeur dans un JSON par son chemin a.b[0].c.",
    doc_en="Reads a value of a JSON by its path a.b[0].c.",
)
def json_value(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    data = inputs.get("json")
    if data is None:
        if not params.get("file"):
            raise NodeError("JsonValue attend `json` relié ou `file`")
        path = as_path(ctx, params.get("file"), "file")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise NodeError(f"JSON illisible {path} : {exc}") from None
    found, value = _walk(data, str(params.get("key") or ""))
    return {"value": value if found else params.get("default"), "found": found}


@flow_node(
    "data.template",
    "Template",
    icon="Type",
    inputs=[port("values", "dict", "Cles en plus pour {cle}", "Extra keys for {key}", {"soft": "maya"})],
    outputs=[port("text", "str", "Texte résolu", "Resolved text", "DAILY_20261023_maya")],
    params=[
        port(
            "text",
            "str",
            "Texte avec {token}, {date:%Y%m%d}, ${variable}, $FLUX",
            "Text with {token}, {date:%Y%m%d}, ${variable}, $FLUX",
            "DAILY_{date:%Y%m%d}_{soft}",
            required=True,
        )
    ],
    raw=("text",),
    shelf=17,
    aliases=["texte", "format", "modele"],
    doc_fr="Compose un texte avec les tokens du run et les cles de values.",
    doc_en="Builds a text from the run tokens and the keys of values.",
)
async def template(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    values: object = inputs.get("values") or {}
    if not isinstance(values, dict):
        raise NodeError("values : dictionnaire attendu")
    extra: Values = {}
    for key, value in cast("Values", values).items():
        extra[str(key)] = "" if value is None else str(value)
    return {"text": ctx.resolve(str(params.get("text") or ""), path_field=True, extra=extra)}


_CONTEXT_OUTPUTS = ("project", "project_path", "asset", "seq", "shot", "user", "date", "time", "flow")


@flow_node(
    "data.context",
    "Context",
    icon="Info",
    outputs=[
        port("project", "str", "Projet du run", "Run project", "DEMO"),
        port("project_path", "dir", "Dossier du projet", "Project folder", "D:/FLUX/DOSSIER_PROJETS/DEMO"),
        port("asset", "str", "Asset (si l'événement le donne)", "Asset (when the event gives it)"),
        port("seq", "str", "Séquence (si l'événement la donne)", "Sequence (when the event gives it)"),
        port("shot", "str", "Shot (si l'événement le donne)", "Shot (when the event gives it)"),
        port("user", "str", "Artiste (MAJUSCULES)", "Artist (UPPER CASE)", "ADAM"),
        port("date", "str", "Date du run AAAA-MM-JJ", "Run date YYYY-MM-DD", "2026-10-23"),
        port("time", "str", "Heure du run HH-MM-SS", "Run time HH-MM-SS", "22-00-00"),
        port("flow", "str", "Nom du flow", "Flow name", "daily_render"),
    ],
    shelf=18,
    aliases=["contexte", "projet", "utilisateur"],
    doc_fr="Les valeurs du run : projet, artiste, date, shot...",
    doc_en="The run values: project, artist, date, shot...",
)
async def context(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    c = ctx.context or {}
    outputs: Values = {}
    for key in _CONTEXT_OUTPUTS:
        outputs[key] = "" if c.get(key) is None else c[key]
    return outputs


# -- data.publish_infos (R1 retakes 3 and 10) ----------------------------------------------

_INFO_OUTS = (
    (
        "mode",
        "str",
        "asset ou shot (vide si le nom n'est pas un nom FLUX)",
        "asset or shot (empty when the name is not a FLUX name)",
        "asset",
    ),
    ("type", "str", "Type de l'asset (char...), vide en shot", "Asset type (char...), empty for a shot", "char"),
    ("name", "str", "Nom de l'asset (hero...), vide en shot", "Asset name (hero...), empty for a shot", "hero"),
    ("ep", "str", "Épisode (vide sans épisode)", "Episode (empty without episodes)", ""),
    ("seq", "str", "Séquence, vide en asset", "Sequence, empty for an asset", "010"),
    ("shot", "str", "Plan, vide en asset", "Shot, empty for an asset", "0010"),
    ("step", "str", "Step (rig, geo, anim...)", "Step (rig, geo, anim...)", "rig"),
    ("task", "str", "Task (rigging, blocking...)", "Task (rigging, blocking...)", "rigging"),
    ("variant", "str", "Variante (main...)", "Variant (main...)", "main"),
    ("soft", "str", "Logiciel du publish", "Software of the publish", "maya"),
    ("project", "str", "Projet", "Project", "demo"),
    ("user", "str", "Artiste", "Artist", "ADAM"),
    ("version", "int", "Version écrite (vide avant le publish)", "Version written (empty before the publish)", 3),
    (
        "file_type",
        "str",
        "Type de fichier (scène, usd, cache, image...)",
        "File type (scene, usd, cache, image...)",
        "scene",
    ),
    ("path", "path", "Fichier publié (vide avant le publish)", "Published file (empty before the publish)", ""),
)


@flow_node(
    "data.publish_infos",
    "PublishInfos",
    icon="Tags",
    inputs=[
        port(
            "infos",
            "any",
            "La sortie infos de PublishRequest ou OnPublish (ou un publish)",
            "The infos output of PublishRequest or OnPublish (or a publish)",
            required=True,
        )
    ],
    outputs=[port(n, t, fr, en, ex) for n, t, fr, en, ex in _INFO_OUTS],
    shelf=8,
    aliases=["infos publish", "publish infos", "step", "task", "shot", "asset", "champs"],
    doc_fr="Éclate les infos d'un publish (PublishRequest, OnPublish) en champs : mode, type et nom de "
    "l'asset ou séquence et plan, step, task, variante, logiciel, projet, artiste, version. Lecture.",
    doc_en="Splits the infos of a publish (PublishRequest, OnPublish) into fields: mode, asset type and name "
    "or sequence and shot, step, task, variant, soft, project, artist, version. Read only.",
)
def publish_infos(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    value = inputs.get("infos")
    record = cast("Values", value) if isinstance(value, dict) else {}
    if "mode" in record and "step" in record:
        infos = record
    elif record.get("path"):  # a publish record
        path = record["path"]
        file_name = record.get("file") or path
        infos = build_infos(file_name, path=path, user=record.get("user") or "", version=record.get("version"))
    elif isinstance(value, str) and value.strip():  # a published file name or path
        infos = build_infos(value, path=value)
    else:
        raise NodeError(
            "PublishInfos attend les infos d'un publish : relie la sortie `infos` de PublishRequest ou OnPublish",
            code="E_PARAM_INVALID",
        )

    known = {key: infos.get(key, "") for key in PUBLISH_INFO_KEYS}
    return {name: known.get(name) for name, *_ in _INFO_OUTS}
