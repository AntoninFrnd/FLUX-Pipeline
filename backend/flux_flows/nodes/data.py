# data.py — nodes that give a value (02_NODES §3). P2: value, get / set variable,
# flow_input; P3: path, python_value, json_value, template, context.
#
# Pure except set_variable. Variables are local to a run (01 §4): the engine
# owns them, casts a written value to the declared type and counts the writes.
# python_value reads a module variable with ast (literal_eval): the file is never
# executed. template keeps its ``text`` raw (registry ``raw``) and resolves it
# itself with its ``values`` as extra {keys}.

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any, Tuple

from flux_flows.nodes.common import as_path
from flux_flows.nodes.contract import NodeError
from flux_flows.nodes.registry import flow_node, port
from flux_flows.ports import plugged_ports
from flux_naming.naming import project_token

VALUE_TYPES = ("str", "int", "float", "bool", "list", "dict", "pattern")
PATH_RELATIVE_TO = ("project", "absolute")
TOKEN_PATH_MODES = ("asset", "shot")
TOKEN_PATH_LEVELS = ("publish", "last", "entity")
_TRUE = ("1", "true", "yes", "oui", "on")
_FALSE = ("0", "false", "no", "non", "off", "")


def cast_literal(kind: str, value: Any) -> Any:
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
            return list(value)
        if kind == "dict":
            if not isinstance(value, dict):
                raise ValueError
            return dict(value)
    except (TypeError, ValueError):
        raise NodeError(f"La valeur {value!r} n'est pas du type {kind}") from None
    return value


@flow_node("data.value", "Value", icon="Hash",
           outputs=[port("value", "any", "La valeur saisie", "The typed value", 3)],
           params=[port("type", "str", "Type de la valeur", "Value type", "int", default="str", choices=VALUE_TYPES),
                   port("value", "any", "Valeur", "Value", 3)],
           shelf=10, aliases=["constante", "const", "nombre", "texte"],
           doc_fr="Une valeur fixe : texte, nombre, booleen, liste, dictionnaire ou motif.",
           doc_en="A fixed value: text, number, boolean, list, dict or pattern.")
async def value(ctx, inputs, params):
    kind = params.get("type") or "str"
    if kind not in VALUE_TYPES:
        raise NodeError(f"Type inconnu '{kind}' (attendu : {', '.join(VALUE_TYPES)})")
    return {"value": cast_literal(kind, params.get("value"))}


@flow_node("data.get_variable", "GetVariable", icon="Variable",
           outputs=[port("value", "any", "Valeur courante de la variable", "Current value of the variable")],
           params=[port("name", "str", "Variable declaree du flow", "Declared flow variable", "copied", required=True)],
           shelf=11, aliases=["variable", "lire"],
           doc_fr="Lit une variable du flow (locale au run).",
           doc_en="Reads a flow variable (local to the run).")
async def get_variable(ctx, inputs, params):
    return {"value": ctx.get_variable(params.get("name") or "")}


@flow_node("data.set_variable", "SetVariable", icon="PenLine",
           inputs=[port("exec", "exec", required=True),
                   port("value", "any", "Nouvelle valeur", "New value", 1, required=True)],
           outputs=[port("then", "exec"), port("on_error", "exec"),
                    port("value", "any", "Valeur ecrite (apres conversion)", "Written value (converted)")],
           params=[port("name", "str", "Variable declaree du flow", "Declared flow variable", "copied", required=True)],
           shelf=12, aliases=["variable", "ecrire", "assigner"],
           doc_fr="Ecrit une variable du flow, convertie selon son type.",
           doc_en="Writes a flow variable, converted to its type.")
async def set_variable(ctx, inputs, params):
    written = ctx.set_variable(params.get("name") or "", inputs.get("value"))
    ctx.log(f"variable {params.get('name')} = {written!r}")
    return {"value": written}


@flow_node("data.flow_input", "FlowInput", icon="LogIn",
           outputs=[port("value", "any", "La valeur remplie pour cette entree (sinon son defaut dans l'interface)",
                         "The value filled in for this input (else its interface default)")],
           params=[port("id", "str", "Quelle entree de l'interface du flow lire (menu : les entrees declarees dans le "
                        "panneau du flow, rien de selectionne)", "Which flow interface input to read (menu: the inputs "
                        "declared in the flow panel, nothing selected)", "dest_folder", required=True)],
           shelf=13, aliases=["parametre", "interface", "entree", "input", "formulaire"],
           doc_fr="Un parametre que l'utilisateur remplit avant de lancer le flow (formulaire du Run, champ d'une page "
                  "TOOL, ou valeur passee par le FlowCall qui appelle ce flow). Le node donne cette valeur au graphe.",
           doc_en="A parameter the user fills in before starting the flow (Run form, field of a TOOL page, or value "
                  "passed by the FlowCall that calls this flow). The node hands that value to the graph.")
async def flow_input(ctx, inputs, params):
    ident = params.get("id") or ""
    if ident not in ctx.interface:
        raise NodeError(f"Le parametre `{ident}` n'est pas dans l'interface du flow")
    value = ctx.interface[ident]
    if ctx.interface_types.get(ident) in ("path", "dir") and isinstance(value, str):
        value = ctx.resolve(value, path_field=True)   # a "$FLUX/DAILY" default is a typed literal
    return {"value": value}


# -- P3 -----------------------------------------------------------------------------

def _posix(path: Any) -> str:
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


@flow_node("data.path", "Path", icon="Route",
           outputs=[port("path", "path", "Chemin resolu", "Resolved path", "D:/FLUX/DAILY/IN"),
                    port("dir", "dir", "Le meme chemin si c'est un dossier existant, sinon vide",
                         "The same path when it is an existing folder, else empty", "D:/FLUX/DAILY/IN")],
           params=[port("value", "path", "Chemin ($FLUX/..., {project_path}/..., relatif au projet)",
                        "Path ($FLUX/..., {project_path}/..., relative to the project)", "$FLUX/DAILY/IN",
                        required=True, wirable=False),
                   port("relative_to", "str", "project (un chemin relatif part du projet) ou absolute",
                        "project (a relative path starts at the project) or absolute", "project",
                        default="project", choices=PATH_RELATIVE_TO, wirable=False)],
           shelf=14, aliases=["chemin", "dossier", "fichier"],
           doc_fr="Un chemin fixe (constante, pas d'entree) ; accepte $FLUX, {token} et ${variable}.",
           doc_en="A fixed path (a constant, no input); accepts $FLUX, {token} and ${variable}.")
def path_(ctx, inputs, params):
    text = params.get("value")
    if params.get("relative_to", "project") == "absolute" and not Path(str(text or "")).is_absolute():
        raise NodeError(f"Chemin absolu attendu, recu {text!r}")
    path = as_path(ctx, text)
    if _outside_pipe(path):
        ctx.log(f"W_ABSOLUTE_PATH : {path} est hors du pipe FLUX", "warn")
    return {"path": _posix(path), "dir": _posix(path) if path.is_dir() else ""}


# -- data.token_path ----------------------------------------------------------------
#
# Same folders as the Publisher (ADR 0097, flux_naming.layout):
#   entity  = assets/{type}/{name} | shots/[{ep}/]{seq}/{shot}
#   publish = {entity}/{step}/{task}/{variant}  (holds vNNN/ and last/)
#   last    = the file last/<base>_last.<ext> points at (publish_layout.find_last_file)
# The episode of a shot comes from its seq token; task defaults to the step's default task.

def _token(value: Any) -> str:
    from flux_naming.naming import format_token

    return "" if value is None else format_token(str(value).strip())


def _need(value: str, name: str, mode: str) -> str:
    if not value:
        raise NodeError(f"TokenPath ({mode}) attend `{name}`", code="E_PARAM_INVALID")
    return value


def _seq_shot(values) -> Tuple[str, str]:
    """seq and shot; a shot token key "010/0010" gives both."""
    seq = _token(values.get("seq"))
    shot_text = "" if values.get("shot") is None else str(values.get("shot")).strip().replace("\\", "/")
    if "/" in shot_text:
        head, _, shot_text = shot_text.rpartition("/")
        seq = seq or _token(head)
    return _need(seq, "seq", "shot"), _need(_token(shot_text), "shot", "shot")


def _token_entity(project: Path, tokens, values) -> Tuple[Dict[str, Any], Path]:
    """(parse_filename-shaped tokens, entity folder) of the node values."""
    from flux_naming import layout
    from flux_naming.tokens import ep_of_seq, type_of_name

    mode = str(values.get("mode") or "asset").strip().lower()
    toks: Dict[str, Any] = {"project": project_token(project), "is_shot": mode == "shot"}
    if mode == "asset":
        name = _need(_token(values.get("name")), "name", mode)
        typ = _token(values.get("type")) or type_of_name(tokens, name) or ""
        known = type_of_name(tokens, name)
        if not typ:
            raise NodeError(f"Asset `{name}` inconnu des tokens : donne son `type`", code="E_PARAM_INVALID")
        if known and known != typ:
            raise NodeError(f"L'asset {name} est de type {known}, pas {typ}", code="E_PARAM_INVALID")
        toks.update(type=typ, name=name)
        return toks, layout.asset_root(project, typ, name)
    seq, shot = _seq_shot(values)
    ep = ep_of_seq(tokens, seq)
    toks.update(seq=seq, shot=shot, ep=ep or "")
    return toks, layout.shot_root(project, seq, shot, ep)


def _token_folders(project: Path, tokens, values) -> Tuple[Path, Path, str]:
    """(entity folder, publish folder, base name) for the token values."""
    from flux_naming import layout
    from flux_naming.constants import DEFAULT_VARIANT
    from flux_naming.naming import build_filename, get_base_name
    from flux_naming.tokens import default_task

    toks, entity = _token_entity(project, tokens, values)
    level = str(values.get("level") or "publish").strip().lower()
    if level == "entity":
        return entity, entity, ""
    mode = "shot" if toks["is_shot"] else "asset"
    step = _need(_token(values.get("step")), "step", mode)
    toks.update(step=step, task=_token(values.get("task")) or default_task(tokens, step, toks["is_shot"]),
                variant=_token(values.get("variant")) or DEFAULT_VARIANT)
    return entity, layout.variant_dir(project, toks), get_base_name(build_filename(toks))


@flow_node("data.token_path", "TokenPath", icon="Waypoints",
           outputs=[port("path", "path", "Chemin resolu (dossier du publish, fichier last ou dossier de l'entite)",
                         "Resolved path (publish folder, last file or entity folder)",
                         "D:/FLUX/DOSSIER_PROJETS/demo/assets/char/hero/geo/modeling/main"),
                    port("dir", "dir", "Le meme chemin si c'est un dossier existant, sinon vide",
                         "The same path when it is an existing folder, else empty"),
                    port("exists", "bool", "Le chemin existe", "The path exists", True)],
           params=[port("mode", "str", "asset (type, nom) ou shot (sequence, plan) : change les entrees du node",
                        "asset (type, name) or shot (sequence, shot): changes the inputs of the node", "asset",
                        default="asset", choices=TOKEN_PATH_MODES,
                        labels={"asset": ("Asset (type, nom)", "Asset (type, name)"),
                                "shot": ("Shot (sequence, plan)", "Shot (sequence, shot)")}),
                   port("project", "str", "Projet (vide : celui du flow)", "Project (empty: the flow's one)", "demo"),
                   port("type", "str", "Type de l'asset (token type : char, props...) ; vide : celui du nom",
                        "Asset type (type token: char, props...); empty: the name's one", "char", tokens="type",
                        when={"mode": ["asset"]}),
                   port("name", "str", "Nom de l'asset (token name)", "Asset name (name token)", "hero",
                        tokens="name", when={"mode": ["asset"]}),
                   port("seq", "str", "Sequence (token seq)", "Sequence (seq token)", "010", tokens="seq",
                        when={"mode": ["shot"]}),
                   port("shot", "str", "Plan (token shot, 010/0010 accepte)",
                        "Shot (shot token, 010/0010 accepted)", "0010", tokens="shot", when={"mode": ["shot"]}),
                   port("step", "str", "Step (token step ou step_shot : geo, rig, anim...)",
                        "Step (step or step_shot token: geo, rig, anim...)", "geo"),
                   port("task", "str", "Task (vide : la task par defaut du step)",
                        "Task (empty: the step's default task)", "modeling"),
                   port("variant", "str", "Variante (main par defaut)", "Variant (main by default)", "main",
                        default="main"),
                   port("level", "str", "publish (dossier du publish), last (fichier last) ou entity "
                        "(dossier de l'asset ou du plan)",
                        "publish (publish folder), last (last file) or entity (asset or shot folder)", "publish",
                        default="publish", choices=TOKEN_PATH_LEVELS),
                   port("ext", "str", "Format du last (level last ; vide : le premier trouve)",
                        "Format of the last (level last; empty: the first found)", "usd", when={"level": ["last"]})],
           shelf=19, aliases=["tokens", "chemin tokens", "publish path", "chemin publish", "dossier publish"],
           doc_fr="Compose un chemin du projet avec les tokens (type, nom, sequence, plan, step, task, variante), "
                  "comme le Publisher : dossier du publish, fichier last ou dossier de l'entite. Lecture.",
           doc_en="Builds a project path from the tokens (type, name, sequence, shot, step, task, variant), like the "
                  "Publisher: publish folder, last file or entity folder. Read only.")
def token_path(ctx, inputs, params):
    from core import tokens_store as token_store

    from flux_flows.nodes.flux import _project

    values = {**params, **inputs}
    _name, project = _project(ctx, values.get("project"))
    for name, allowed in (("mode", TOKEN_PATH_MODES), ("level", TOKEN_PATH_LEVELS)):
        got = str(values.get(name) or allowed[0]).strip().lower()
        if got not in allowed:
            raise NodeError(f"{name} inconnu '{got}' ({', '.join(allowed)})", code="E_PARAM_INVALID")
    project = Path(project)
    entity, folder, base = _token_folders(project, token_store.load_tokens(project), values)
    level = str(values.get("level") or "publish").strip().lower()
    path = entity if level == "entity" else folder
    if level == "last":
        from core.publish_store import last_pointer
        from core.publish_store.publish_layout import find_last_file

        ext = str(values.get("ext") or "").strip().lstrip(".").lower()
        found = find_last_file(folder, base, ext or None)
        if found is not None:
            path = Path(found)
        elif ext:
            path = last_pointer.last_path(folder, base, f".{ext}")
        else:
            return {"path": "", "dir": "", "exists": False}
    return {"path": _posix(path), "dir": _posix(path) if path.is_dir() else "", "exists": path.exists()}


def _module_value(source: str, name: str) -> Tuple[bool, Any]:
    """Value of the last top level ``name = <literal>`` of *source*, never executed."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise NodeError(f"Fichier Python illisible : {exc.msg} (ligne {exc.lineno})") from None
    found, value = False, None
    for stmt in tree.body:
        targets = []
        if isinstance(stmt, ast.Assign):
            targets, node = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            targets, node = [stmt.target], stmt.value
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            try:
                value, found = ast.literal_eval(node), True
            except ValueError:
                raise NodeError(f"`{name}` n'est pas une valeur simple (texte, nombre, liste, dict) : "
                                "le fichier n'est jamais execute") from None
    return found, value


@flow_node("data.python_value", "PythonValue", icon="FileCode",
           outputs=[port("value", "any", "Valeur de la variable", "Variable value", ["maya", "houdini"])],
           params=[port("file", "path", "Fichier .py", ".py file", "$FLUX/CONFIG/extensions/values.py", required=True),
                   port("name", "str", "Variable du module", "Module variable", "SOFTS", required=True)],
           shelf=15, aliases=["python", "variable", "config"],
           doc_fr="Lit une variable d'un fichier Python sans l'executer (valeurs simples seulement).",
           doc_en="Reads a variable of a Python file without running it (plain values only).")
def python_value(ctx, inputs, params):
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


def _walk(data: Any, key: str) -> Tuple[bool, Any]:
    pos = 0
    for m in _KEY_PART.finditer(key):
        if m.start() != pos and key[pos:m.start()] != ".":
            raise NodeError(f"Cle invalide `{key}` (ex. a.b[0].c)", code="E_PARAM_INVALID")
        pos = m.end()
        if m.group(1) is not None:
            if not isinstance(data, dict) or m.group(1) not in data:
                return False, None
            data = data[m.group(1)]
        else:
            idx = int(m.group(2))
            if not isinstance(data, list) or not -len(data) <= idx < len(data):
                return False, None
            data = data[idx]
    if pos != len(key):
        raise NodeError(f"Cle invalide `{key}` (ex. a.b[0].c)", code="E_PARAM_INVALID")
    return True, data


@flow_node("data.json_value", "JsonValue", icon="Braces",
           inputs=[port("json", "dict", "Donnees (sinon le fichier)", "Data (else the file)")],
           outputs=[port("value", "any", "Valeur trouvee", "Value found", "v002"),
                    port("found", "bool", "Vrai si la cle existe", "True when the key exists", True)],
           params=[port("file", "path", "Fichier .json (si json n'est pas relie)", ".json file (when json is not linked)",
                        "$FLUX/CONFIG/settings.json"),
                   port("key", "str", "Chemin pointe a.b[0].c", "Dotted path a.b[0].c", "shots[0].name", required=True),
                   port("default", "any", "Valeur si la cle manque", "Value when the key is missing")],
           shelf=16, aliases=["json", "cle", "lire"],
           doc_fr="Lit une valeur dans un JSON par son chemin a.b[0].c.",
           doc_en="Reads a value of a JSON by its path a.b[0].c.")
def json_value(ctx, inputs, params):
    data = inputs.get("json")
    if data is None:
        if not params.get("file"):
            raise NodeError("JsonValue attend `json` relie ou `file`")
        path = as_path(ctx, params.get("file"), "file")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise NodeError(f"JSON illisible {path} : {exc}") from None
    found, value = _walk(data, str(params.get("key") or ""))
    return {"value": value if found else params.get("default"), "found": found}


@flow_node("data.template", "Template", icon="Type",
           inputs=[port("values", "dict", "Cles en plus pour {cle}", "Extra keys for {key}", {"soft": "maya"})],
           outputs=[port("text", "str", "Texte resolu", "Resolved text", "DAILY_20261023_maya")],
           params=[port("text", "str", "Texte avec {token}, {date:%Y%m%d}, ${variable}, $FLUX",
                        "Text with {token}, {date:%Y%m%d}, ${variable}, $FLUX", "DAILY_{date:%Y%m%d}_{soft}",
                        required=True)],
           raw=("text",), shelf=17, aliases=["texte", "format", "modele"],
           doc_fr="Compose un texte avec les tokens du run et les cles de values.",
           doc_en="Builds a text from the run tokens and the keys of values.")
async def template(ctx, inputs, params):
    values = inputs.get("values") or {}
    if not isinstance(values, dict):
        raise NodeError("values : dictionnaire attendu")
    extra = {str(k): ("" if v is None else str(v)) for k, v in values.items()}
    return {"text": ctx.resolve(str(params.get("text") or ""), path_field=True, extra=extra)}


_CONTEXT_OUTPUTS = ("project", "project_path", "asset", "seq", "shot", "user", "date", "time", "flow")


@flow_node("data.context", "Context", icon="Info",
           outputs=[port("project", "str", "Projet du run", "Run project", "DEMO"),
                    port("project_path", "dir", "Dossier du projet", "Project folder", "D:/FLUX/DOSSIER_PROJETS/DEMO"),
                    port("asset", "str", "Asset (si l'evenement le donne)", "Asset (when the event gives it)"),
                    port("seq", "str", "Sequence (si l'evenement la donne)", "Sequence (when the event gives it)"),
                    port("shot", "str", "Shot (si l'evenement le donne)", "Shot (when the event gives it)"),
                    port("user", "str", "Artiste (MAJUSCULES)", "Artist (UPPER CASE)", "ADAM"),
                    port("date", "str", "Date du run AAAA-MM-JJ", "Run date YYYY-MM-DD", "2026-10-23"),
                    port("time", "str", "Heure du run HH-MM-SS", "Run time HH-MM-SS", "22-00-00"),
                    port("flow", "str", "Nom du flow", "Flow name", "daily_render")],
           shelf=18, aliases=["contexte", "projet", "utilisateur"],
           doc_fr="Les valeurs du run : projet, artiste, date, shot...", doc_en="The run values: project, artist, date, shot...")
async def context(ctx, inputs, params):
    c = ctx.context or {}
    return {k: ("" if c.get(k) is None else c.get(k)) for k in _CONTEXT_OUTPUTS}


# -- data.publish_infos (R1 retakes 3 and 10) ----------------------------------------------

_INFO_OUTS = (
    ("mode", "str", "asset ou shot (vide si le nom n'est pas un nom FLUX)", "asset or shot (empty when the name is "
     "not a FLUX name)", "asset"),
    ("type", "str", "Type de l'asset (char...), vide en shot", "Asset type (char...), empty for a shot", "char"),
    ("name", "str", "Nom de l'asset (hero...), vide en shot", "Asset name (hero...), empty for a shot", "hero"),
    ("ep", "str", "Episode (vide sans episode)", "Episode (empty without episodes)", ""),
    ("seq", "str", "Sequence, vide en asset", "Sequence, empty for an asset", "010"),
    ("shot", "str", "Plan, vide en asset", "Shot, empty for an asset", "0010"),
    ("step", "str", "Step (rig, geo, anim...)", "Step (rig, geo, anim...)", "rig"),
    ("task", "str", "Task (rigging, blocking...)", "Task (rigging, blocking...)", "rigging"),
    ("variant", "str", "Variante (main...)", "Variant (main...)", "main"),
    ("soft", "str", "Logiciel du publish", "Software of the publish", "maya"),
    ("project", "str", "Projet", "Project", "demo"),
    ("user", "str", "Artiste", "Artist", "ADAM"),
    ("version", "int", "Version ecrite (vide avant le publish)", "Version written (empty before the publish)", 3),
    ("file_type", "str", "Type de fichier (scene, usd, cache, image...)", "File type (scene, usd, cache, image...)",
     "scene"),
    ("path", "path", "Fichier publie (vide avant le publish)", "Published file (empty before the publish)", ""),
)


@flow_node("data.publish_infos", "PublishInfos", icon="Tags",
           inputs=[port("infos", "any", "La sortie infos de PublishRequest ou OnPublish (ou un publish)",
                        "The infos output of PublishRequest or OnPublish (or a publish)", required=True)],
           outputs=[port(n, t, fr, en, ex) for n, t, fr, en, ex in _INFO_OUTS],
           shelf=8, aliases=["infos publish", "publish infos", "step", "task", "shot", "asset", "champs"],
           doc_fr="Eclate les infos d'un publish (PublishRequest, OnPublish) en champs : mode, type et nom de "
                  "l'asset ou sequence et plan, step, task, variante, logiciel, projet, artiste, version. Lecture.",
           doc_en="Splits the infos of a publish (PublishRequest, OnPublish) into fields: mode, asset type and name "
                  "or sequence and shot, step, task, variant, soft, project, artist, version. Read only.")
def publish_infos(ctx, inputs, params):
    from flux_flows.nodes.flux import PUBLISH_INFO_KEYS, publish_infos as build

    value = inputs.get("infos")
    if isinstance(value, dict) and "mode" in value and "step" in value:
        infos = value
    elif isinstance(value, dict) and value.get("path"):          # a publish record
        infos = build(value.get("file") or value["path"], path=value["path"], user=value.get("user") or "",
                      version=value.get("version"))
    elif isinstance(value, str) and value.strip():               # a published file name or path
        infos = build(value, path=value)
    else:
        raise NodeError("PublishInfos attend les infos d'un publish : relie la sortie `infos` de PublishRequest ou "
                        "OnPublish", code="E_PARAM_INVALID")
    out = {k: infos.get(k, "") for k in PUBLISH_INFO_KEYS}
    return {name: out.get(name) for name, *_ in _INFO_OUTS}
