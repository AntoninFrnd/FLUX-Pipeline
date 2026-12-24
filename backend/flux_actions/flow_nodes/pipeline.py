"""pipeline.py — the Flows nodes that act on the pipe through the v1 actions (02_NODES §7): legacy_command,
publish_file, resolve_path, call_function, conform, proxy, USD check / flatten, refresh, refuse_publish.
A node pack of the FLUX backend (node_packs.py): it may import core and the feature doors, Flows never
imports it. What Flows itself knows of a publish is in flux_flows/core/publish_records.py.

flux.legacy_command runs a v1 command (flux_core public API: get_command,
cast_value) with a shim carrying ``.buffer.context``, the only part of the v1
ActionQuery the commands read. flux_core itself is not modified. The command
runs on its own event loop in a FLOWS pool thread: v1 commands block inside
their ``async run``. Its dynamic ports come from ``params.ports`` (migration,
01 §15): inputs are v1 parameter names, outputs the keys it returns.

The P3 nodes reuse the v1 bodies the same way (_run_v1: usd_check, usd_flatten,
refresh_*) or the v1 runner (publish, conform, proxy); v2 adds on top: never
overwrite by default, containment of overwrite (common.check_destructive_target),
a simulate() that writes nothing. publish_core is not touched (zone a risque).

The other nodes of the family are in the packs of their bricks (production, activity, calendar).
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from flux_core import CommandBase
from flux_flows.nodes.common import as_bool, as_path, check_destructive_target
from flux_flows.nodes.contract import NodeContext, NodeError, required_text, text_of
from flux_flows.nodes.registry import flow_node, port
from flux_flows.core.ports import plugged_ports
from flux_flows.core.publish_records import PROBE_KEY, REFUSED_CODE, publish_record

# What a node receives as inputs and params, and what it returns: {port name: value}.
Values = dict[str, Any]
# A node body or its dry run.
NodeFunction = Callable[[NodeContext, Values, Values], Values]

# -- legacy v1 command ----------------------------------------------------------


class NodeLogger:
    """logging.Logger look-alike: v1 commands log into the node's log."""

    def __init__(self, ctx: NodeContext) -> None:
        self._ctx = ctx

    def _out(self, level: str, msg: object, *args: object) -> None:
        try:
            text = str(msg) % args if args else str(msg)
        except (TypeError, ValueError):
            # The arguments do not match the format: show them all rather than lose the message.
            text = " ".join(map(str, (msg, *args)))
        self._ctx.log(text, level)

    def debug(self, msg: object, *args: object, **kwargs: object) -> None:
        """Dropped: the node's log is read by artists."""

    def info(self, msg: object, *args: object, **kwargs: object) -> None:
        self._out("info", msg, *args)

    def warning(self, msg: object, *args: object, **kwargs: object) -> None:
        self._out("warn", msg, *args)

    warn = warning

    def error(self, msg: object, *args: object, **kwargs: object) -> None:
        self._out("error", msg, *args)

    exception = error
    critical = error

    def log(self, level: object, msg: object, *args: object, **kwargs: object) -> None:
        self._out("info", msg, *args)


def _legacy_command(params: Values) -> type[CommandBase]:
    # Imported here: the commands import feature code, and only these nodes need them.
    from flux_core import CommandNotFound, get_command  # noqa: PLC0415

    from flux_actions import commands as _commands  # noqa: F401, PLC0415  # pyright: ignore[reportUnusedImport]

    key = params.get("command") or ""
    try:
        return cast("type[CommandBase]", get_command(key))
    except CommandNotFound:
        raise NodeError(f"Commande v1 inconnue '{key}'") from None


def _legacy_values(cls: type[CommandBase], inputs: Values, params: Values) -> Values:
    """v1 parameter values: declared defaults < params.params < linked inputs."""
    from flux_core import ParameterCastError, cast_value  # noqa: PLC0415

    specs = cls.merged_parameters()
    fixed: object = params.get("params") or {}
    plugged: object = inputs.get("inputs") or {}
    if not isinstance(fixed, dict) or not isinstance(plugged, dict):
        raise NodeError("params et inputs de LegacyCommand sont des dictionnaires")
    literals = cast("Values", fixed)
    linked = cast("Values", plugged)

    names = set(specs) | set(literals) | set(linked)
    for key in inputs:
        if key not in ("exec", "inputs"):
            names.add(key)

    values: Values = {}
    for name in sorted(names):
        raw = specs.get(name, {}).get("value")
        if name in literals:
            raw = literals[name]
        if name in linked:
            raw = linked[name]
        if inputs.get(name) is not None:
            raw = inputs[name]
        if raw is None:
            values[name] = None
            continue
        kind = specs.get(name, {}).get("type", "str")
        try:
            values[name] = cast_value(kind, raw)
        except ParameterCastError as exc:
            raise NodeError(f"Parametre `{name}` : {exc}") from None
    return values


def _legacy_context(ctx: NodeContext) -> Values:
    """The run context under the names the v1 commands read."""
    context = dict(ctx.context)
    context.setdefault("project_name", context.get("project"))
    return context


def _simulate_legacy(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    key = params.get("command") or "?"
    return {
        "lines": [{"kind": "legacy", "text_fr": f"executerait la commande v1 `{key}` (non simulee)"}],
        "outputs": {"outputs": {}},
    }


@flow_node(
    "flux.legacy_command",
    "LegacyCommand",
    icon="History",
    inputs=[
        port("exec", "exec", required=True),
        port("inputs", "dict", "Valeurs des parametres v1", "v1 parameter values", {"source": "a.exr"}),
    ],
    outputs=[
        port("then", "exec"),
        port("on_error", "exec"),
        port("outputs", "dict", "Sorties de la commande v1", "v1 command outputs"),
    ],
    params=[
        port("command", "str", "Cle de la commande v1", "v1 command key", "conform_texture", required=True),
        port("params", "dict", "Valeurs fixes des parametres v1", "Fixed v1 parameter values"),
    ],
    destructive=True,
    simulate=_simulate_legacy,
    aliases=["v1", "commande", "legacy"],
    doc_fr="Execute une commande d'action v1 (flows migres). Effet inconnu : jamais lance en essai a blanc.",
    doc_en="Runs a v1 action command (migrated flows). Unknown effect: never run in a dry run.",
)
def legacy_command(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    cls = _legacy_command(params)
    values = _legacy_values(cls, inputs, params)
    # v1 commands only call the logging methods NodeLogger has.
    logger = cast("logging.Logger", NodeLogger(ctx))
    context = _legacy_context(ctx)
    if not cls.check_context_metadata(context, logger):
        raise NodeError(f"La commande `{cls.command_key}` demande : {', '.join(cls.required_metadata)}")
    shim = SimpleNamespace(buffer=SimpleNamespace(context=context))
    result: object = asyncio.run(cls().run(values, shim, logger)) or {}
    if not isinstance(result, dict):
        raise NodeError("La commande v1 n'a pas rendu de dictionnaire")
    return {**result, "outputs": dict(result)}


def _run_v1(ctx: NodeContext, key: str, values: Values) -> Values:
    """Run the v1 command *key* as the body of a v2 node (same shim as LegacyCommand)."""
    cls = _legacy_command({"command": key})
    shim = SimpleNamespace(buffer=SimpleNamespace(context=_legacy_context(ctx)))
    try:
        logger = cast("logging.Logger", NodeLogger(ctx))
        out: object = asyncio.run(cls().run(values, shim, logger)) or {}
    except NodeError:
        raise
    except FileNotFoundError as exc:
        raise NodeError(f"{key} : introuvable ({exc.filename or exc})") from None
    except (ValueError, OSError, RuntimeError) as exc:
        raise NodeError(f"{key} : {exc}") from None
    return out if isinstance(out, dict) else {}


# -- P3 helpers -----------------------------------------------------------------

_EXEC = port("exec", "exec", required=True)
_EXITS = [
    port("then", "exec", "Suite si reussi", "Next step on success"),
    port("on_error", "exec", "Suite en cas d'erreur", "Next step on error"),
]
# ``exec?`` readers (02 §1): not linked, the node is pure; linked, it runs there.
_OPT_EXEC = port(
    "exec",
    "exec",
    "Optionnel : relie, la lecture se fait a cet endroit du flow",
    "Optional: linked, the read runs at this point of the flow",
)
_OPT_THEN = port("then", "exec", "Suite (si exec est relie)", "Next step (when exec is linked)")

_VERSION_PARAM_RE = re.compile(r"^(live|v\d+)$")


def _line(kind: str, text: str, path: object = None) -> Values:
    return {"kind": kind, "text_fr": text, "path": str(path) if path is not None else None}


def flow_project(ctx: NodeContext, value: object) -> tuple[str, Path]:
    """(name, folder) of the project asked, the run's project when empty."""
    context = ctx.context or {}
    name = text_of(value) or text_of(context.get("project"))
    if not name:
        raise NodeError("Pas de projet : relie `project` ou lance le flow dans un projet")
    if name == context.get("project") and context.get("project_path"):
        return name, Path(context["project_path"])
    folders = plugged_ports().folders
    try:
        path = folders.project_dir(name)
    except Exception as exc:  # noqa: BLE001 - FLUX_ROOT missing: say it on the node
        raise NodeError(f"Projet `{name}` introuvable : {exc}") from None
    if not path.is_dir():
        raise NodeError(f"Projet introuvable : {name} ({path})")
    return name, path


# -- flux.publish_fields (flux.find_publishes is in the calendar brick's node pack) ----


@flow_node(
    "flux.publish_fields",
    "PublishFields",
    icon="Tags",
    inputs=[
        port(
            "publish",
            "publish",
            "Un publish (FindPublishes, PublishFile)",
            "A publish (FindPublishes, PublishFile)",
            required=True,
        )
    ],
    outputs=[
        port("path", "path", "Fichier publie", "Published file"),
        port("dir", "dir", "Dossier du publish", "Publish folder"),
        port(
            "name",
            "str",
            "Nom de base (sans live / vNNN)",
            "Base name (without live / vNNN)",
            "demo_char_hero_geo_modeling_main",
        ),
        port("version", "int", "Version (vide pour live)", "Version (empty for live)", 3),
        port("user", "str", "Artiste", "Artist", "ADAM"),
        port("date", "str", "Date du publish", "Publish date", "2026-10-23"),
        port("soft", "str", "Logiciel (deduit de l'extension)", "Soft (from the extension)", "maya"),
        port("type", "str", "Type (deduit de l'extension)", "Type (from the extension)", "video"),
    ],
    shelf=42,
    aliases=["champs publish", "chemin publish", "publish path"],
    doc_fr="Lit les champs d'un publish : chemin, dossier, nom, version, artiste, date, logiciel, type.",
    doc_en="Reads the fields of a publish: path, folder, name, version, artist, date, soft, type.",
)
def publish_fields(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    value: object = inputs.get("publish")
    if isinstance(value, dict):
        carried = cast("Values", value)
        if not carried.get("path"):
            raise NodeError("Publish sans chemin")
        record = publish_record(carried["path"])
        # What the publish carries wins over what its path says.
        for key, given in carried.items():
            if given not in (None, ""):
                record[key] = given
    elif text_of(value):
        record = publish_record(as_path(ctx, value, "publish"))
    else:
        raise NodeError("PublishFields attend un publish : relie FindPublishes ou PublishFile")
    fields: Values = {}
    for key in ("path", "dir", "name", "version", "user", "date", "soft", "type"):
        fields[key] = record.get(key)
    return fields


# -- flux.resolve_path --------------------------------------------------------------


@flow_node(
    "flux.resolve_path",
    "ResolvePath",
    icon="Link",
    inputs=[_OPT_EXEC],
    outputs=[
        _OPT_THEN,
        port("path", "path", "Fichier live ou vNNN (vide si absent)", "live or vNNN file (empty when missing)"),
        port("dir", "dir", "Dossier du publish", "Publish folder"),
        port("exists", "bool", "Le fichier existe", "The file exists", True),
    ],
    params=[
        port("project", "str", "Projet (vide : celui du flow)", "Project (empty: the flow's one)", "demo"),
        port("type", "str", "Type de l'asset (token type)", "Asset type (type token)", "char", tokens="type"),
        port("name", "str", "Nom de l'asset (token name)", "Asset name (name token)", "hero", tokens="name"),
        port("step", "str", "Step (token step)", "Step (step token)", "geo", tokens="step"),
        port(
            "task",
            "str",
            "Task (vide : la task par defaut du step)",
            "Task (empty: the step's default task)",
            "modeling",
        ),
        port("variant", "str", "Variante (main par defaut)", "Variant (main by default)", "main", default="main"),
        port("version", "str", "live ou vNNN", "live or vNNN", "live", default="live"),
    ],
    shelf=43,
    aliases=["chemin asset", "resoudre", "path", "live"],
    doc_fr="Donne le chemin publie d'un asset (dossier du publish, fichier live ou d'une version). Lecture.",
    doc_en="Gives the published path of an asset (publish folder, live or version file). Read only.",
)
def resolve_path(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    # Imported here: the pipe code is only needed when the node runs.
    from core.publish_store.publish_layout import find_live_file, find_version_file  # noqa: PLC0415
    from core.publish_store.resolve import explain_unresolved_publish, resolve_publish_path  # noqa: PLC0415
    from core.tokens_store import load_tokens  # noqa: PLC0415
    from flux_naming.constants import DEFAULT_VARIANT, LIVE_LABEL  # noqa: PLC0415
    from flux_naming.naming import build_asset_filename, get_base_name  # noqa: PLC0415
    from flux_naming.tokens import default_task  # noqa: PLC0415

    _name, project_path = flow_project(ctx, params.get("project"))
    asset_type = required_text(params.get("type"), "type").lower()
    name = required_text(params.get("name"), "name").lower()
    step = required_text(params.get("step"), "step").lower()
    task = text_of(params.get("task")).lower() or default_task(load_tokens(project_path), step)
    version = (text_of(params.get("version")) or LIVE_LABEL).lower()
    if not _VERSION_PARAM_RE.match(version):
        raise NodeError(f"version : live ou vNNN attendu, recu `{version}`", code="E_PARAM_INVALID")
    variant = text_of(params.get("variant")).lower() or DEFAULT_VARIANT
    filename = build_asset_filename(project_path.name, asset_type, name, step, task, variant)
    folder = resolve_publish_path(project_path, filename)
    if folder is None:
        raise NodeError(explain_unresolved_publish(project_path, filename))
    base = get_base_name(filename)
    found = find_live_file(folder, base) if version == LIVE_LABEL else find_version_file(folder, base, version)
    return {"path": str(found) if found else None, "dir": str(folder), "exists": bool(found and found.exists())}


# -- flux.publish_file --------------------------------------------------------------


def _publish_args(ctx: NodeContext, inputs: Values, params: Values) -> tuple[Path, str | None, str, str, Path]:
    """(source file, FLUX name asked, user, project name, project folder) of a publish node."""
    source = as_path(ctx, inputs.get("source"), "fichier a publier")
    target = text_of(params.get("target_name")) or None
    context = ctx.context or {}
    project, project_path = flow_project(ctx, None)
    return source, target, text_of(context.get("user")) or "unknown", project, project_path


def _simulate_publish_file(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    from core.publish_store.live_pointer import live_path  # noqa: PLC0415
    from core.publish_store.publish_layout import next_publish_version  # noqa: PLC0415

    from flux_actions.runner import preview_publish_action  # noqa: PLC0415

    source, target, user, project, project_path = _publish_args(ctx, inputs, params)
    logger = cast("logging.Logger", NodeLogger(ctx))
    dest = preview_publish_action(source, project_path, user, project, target, logger=logger)
    if dest is None:
        raise NodeError(f"`{target or source.name}` ne se resout pas dans le projet (nom non conforme aux tokens)")
    rec = publish_record(Path(dest) / (target or source.name))
    ext = rec["ext"] or source.suffix
    version = next_publish_version(Path(dest), rec["name"], ext) if Path(dest).is_dir() else 1
    path = live_path(Path(dest), rec["name"], ext)
    lines = [_line("publish", f"publierait {source} comme {rec['name']} v{version:03d} dans {dest}", path)]
    if not source.exists():
        lines.append(_line("warn", f"{source} n'existe pas encore", source))
    return {"lines": lines, "outputs": {"publish": publish_record(path, user=user), "path": str(path)}}


@flow_node(
    "flux.publish_file",
    "PublishFile",
    icon="PackagePlus",
    inputs=[
        _EXEC,
        port(
            "source",
            "path",
            "Fichier a publier",
            "File to publish",
            "work/demo_char_hero_geo_modeling_main.usd",
            required=True,
        ),
    ],
    outputs=[
        *_EXITS,
        port("publish", "publish", "Le publish cree", "The publish made"),
        port("path", "path", "Fichier live publie", "Published live file"),
    ],
    params=[
        port(
            "target_name",
            "str",
            "Nom FLUX du publish (vide : nom du fichier)",
            "FLUX name of the publish (empty: file name)",
            "demo_char_hero_geo_modeling_main.usd",
        ),
        port("description", "str", "Description du publish", "Publish description", "Retake lumiere", default=""),
    ],
    effect=True,
    simulate=_simulate_publish_file,
    shelf=82,
    aliases=["publier", "publish", "version"],
    doc_fr="Publie un fichier dans le layout FLUX (nouvelle vNNN et live), comme le Publisher.",
    doc_en="Publishes a file into the FLUX layout (new vNNN and live), like the Publisher.",
)
def publish_file(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    from features.publisher.api import hearing_warnings  # noqa: PLC0415
    from flux_actions.runner import run_publish_action  # noqa: PLC0415

    source, target, user, project, project_path = _publish_args(ctx, inputs, params)
    if not source.is_file():
        raise NodeError(f"Fichier a publier introuvable : {source}")
    description = text_of(params.get("description"))
    logger = cast("logging.Logger", NodeLogger(ctx))
    with hearing_warnings() as warnings:
        dest = run_publish_action(source, project_path, description, user, project, target, logger=logger)
    if dest is None:
        raise NodeError(f"Le publish de {source.name} a echoue (voir le journal du node)")
    context = ctx.context or {}
    record = publish_record(dest, user=user, date=context.get("date"), time=context.get("time"))
    ctx.log(f"publie : {source} -> {dest}")
    for warning in warnings:
        ctx.log(f"attention : {warning}")
    return {"publish": record, "path": str(dest)}


# -- flux.call_function -------------------------------------------------------------


def _function_ref(params: Values) -> tuple[str, str]:
    from flux_actions.commands.call_function import check_function_ref  # noqa: PLC0415

    ref = text_of(params.get("function"))
    try:
        return check_function_ref(ref)
    except ValueError as exc:
        raise NodeError(str(exc), code="E_PARAM_INVALID") from None


def _call_args(inputs: Values) -> Values:
    args: object = inputs.get("args")
    if args is None:
        return {}
    if not isinstance(args, dict):
        raise NodeError(f"args : dictionnaire attendu, recu {type(args).__name__}")
    return dict(cast("Values", args))


def _simulate_call_function(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    module, name = _function_ref(params)
    args = _call_args(inputs)
    return {
        "lines": [_line("call", f"appellerait {module}:{name}({', '.join(sorted(args))}) (non execute)")],
        "outputs": {"result": None},
    }


@flow_node(
    "flux.call_function",
    "CallFunction",
    icon="SquareFunction",
    inputs=[_EXEC, port("args", "dict", "Arguments de la fonction", "Function arguments", {"project_name": "DEMO"})],
    outputs=[*_EXITS, port("result", "any", "Ce que la fonction renvoie", "What the function returns")],
    params=[
        port(
            "function",
            "str",
            "package.module:fonction (packages features, core, dcc de FLUX)",
            "package.module:function (FLUX packages features, core, dcc)",
            "features.production.api:load_production",
            required=True,
        )
    ],
    destructive=True,
    simulate=_simulate_call_function,
    shelf=83,
    aliases=["fonction", "python", "api"],
    doc_fr="Appelle une fonction du code de FLUX (features, core, dcc). Code libre : jamais lance en essai "
    "a blanc. Un argument absent prend la valeur du contexte du meme nom.",
    doc_en="Calls a function of the FLUX code (features, core, dcc). Free code: never run in a dry run. "
    "A missing argument takes the context value of the same name.",
)
def call_function(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    from flux_actions.commands.call_function import coerce_argument, resolve_function  # noqa: PLC0415

    _function_ref(params)
    ref = text_of(params.get("function"))
    try:
        func = resolve_function(ref)
    except (ValueError, ImportError) as exc:
        raise NodeError(f"Fonction introuvable `{ref}` : {exc}", code="E_PARAM_INVALID") from None
    args = _call_args(inputs)
    signature = inspect.signature(func)
    extra = _extra_arguments(ref, signature, args)

    context = _legacy_context(ctx)
    kwargs: Values = {}
    for name, arg in signature.parameters.items():
        if arg.kind in (arg.VAR_POSITIONAL, arg.VAR_KEYWORD):
            continue
        value = args.get(name)
        if value is None and name in context:
            value = context[name]
        if value is not None:
            kwargs[name] = coerce_argument(value, arg.annotation)
    kwargs.update(extra)
    ctx.log(f"appel : {ref}({', '.join(kwargs)})")
    result = func(**kwargs)
    if inspect.iscoroutine(result):
        result = asyncio.run(result)
    return {"result": result}


def _extra_arguments(ref: str, signature: inspect.Signature, args: Values) -> Values:
    """The arguments only **kwargs can take; a NodeError when the function has none."""
    takes_any = False
    for parameter in signature.parameters.values():
        if parameter.kind == parameter.VAR_KEYWORD:
            takes_any = True

    extra: Values = {}
    for name, value in args.items():
        if name not in signature.parameters:
            extra[name] = value
    if extra and not takes_any:
        raise NodeError(f"`{ref}` n'a pas d'argument {', '.join(sorted(extra))}", code="E_PARAM_INVALID")
    return extra


# -- flux.conform_texture / generate_proxy ------------------------------------------


def _conform_args(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    source = as_path(ctx, inputs.get("source"), "texture source")
    out_dir = as_path(ctx, params.get("out_dir"), "dossier de sortie") if text_of(params.get("out_dir")) else None
    force = as_bool(params.get("force"), False)
    if force:  # re-conversion overwrites the .tx already there
        check_destructive_target(out_dir or (source if source.is_dir() else source.parent))
    return {
        "source": source,
        "out_dir": out_dir,
        "colorconvert": as_bool(params.get("colorconvert"), True),
        "color_in": text_of(params.get("color_in")) or None,
        "color_out": text_of(params.get("color_out")) or None,
        "force": force,
    }


def _simulate_conform(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    from features.publisher.api import expand_inputs  # noqa: PLC0415

    args = _conform_args(ctx, inputs, params)
    sources = expand_inputs(str(args["source"]))
    tx: list[str] = []
    for source in sources:
        folder: Path = args["out_dir"] or source.parent
        tx.append(str(folder / f"{source.stem}.tx"))

    where = args["out_dir"] or "a cote des sources"
    lines = [_line("conform", f"convertirait {len(sources)} textures en .tx ({where})", args["source"])]
    if not sources:
        lines.append(_line("warn", f"aucune texture trouvee pour {args['source']}", args["source"]))
    return {"lines": lines, "outputs": {"tx_paths": tx, "converted": len(sources), "skipped": 0}}


@flow_node(
    "flux.conform_texture",
    "ConformTexture",
    icon="Palette",
    inputs=[
        _EXEC,
        port(
            "source",
            "path",
            "Texture, dossier ou motif UDIM (<UDIM>)",
            "Texture, folder or UDIM pattern (<UDIM>)",
            "tex/hero_basecolor.<UDIM>.exr",
            required=True,
        ),
    ],
    outputs=[
        *_EXITS,
        port("tx_paths", "list[path]", "Fichiers .tx", ".tx files"),
        port("converted", "int", "Textures converties", "Textures converted", 4),
        port("skipped", "int", "Textures deja a jour", "Textures already up to date", 0),
    ],
    params=[
        port(
            "out_dir",
            "dir",
            "Dossier de sortie (vide : a cote des sources)",
            "Output folder (empty: next to the sources)",
        ),
        port(
            "colorconvert",
            "bool",
            "Convertir l'espace couleur (sRGB vers lineaire)",
            "Convert the color space (sRGB to linear)",
            True,
            default=True,
        ),
        port("color_in", "str", "Espace d'entree des maps couleur", "Input space of color maps", "srgb_texture"),
        port("color_out", "str", "Espace de sortie des maps couleur", "Output space of color maps", "scene_linear"),
        port(
            "force",
            "bool",
            "Reconvertir meme a jour (ecrase les .tx)",
            "Reconvert even when up to date (overwrites the .tx)",
            False,
            default=False,
        ),
    ],
    destructive={"param": "force", "equals": True},
    simulate=_simulate_conform,
    shelf=84,
    aliases=["tx", "texture", "mipmap", "karma"],
    doc_fr="Convertit une texture ou un set UDIM en .tx mipmappes pour Karma (OpenImageIO, aucune licence).",
    doc_en="Converts a texture or a UDIM set to mipped .tx for Karma (OpenImageIO, no license).",
)
def conform_texture(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    from flux_actions.runner import run_conform_texture_action  # noqa: PLC0415

    args = _conform_args(ctx, inputs, params)
    logger = cast("logging.Logger", NodeLogger(ctx))
    out = run_conform_texture_action(
        args["source"],
        args["out_dir"],
        args["colorconvert"],
        args["color_in"],
        args["color_out"],
        args["force"],
        logger=logger,
    )
    if out is None:
        raise NodeError(f"Conversion .tx echouee pour {args['source']} (voir le journal du node)")
    return {
        "tx_paths": list(out.get("tx_paths") or []),
        "converted": int(out.get("converted") or 0),
        "skipped": int(out.get("skipped") or 0),
    }


def _number(value: object, kind: type[int] | type[float], what: str) -> int | float | None:
    if value is None or value == "":
        return None
    try:
        return kind(cast("str", value))
    except (TypeError, ValueError):
        raise NodeError(f"{what} : nombre attendu, recu {value!r}", code="E_PARAM_INVALID") from None


def _proxy_args(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    source = as_path(ctx, inputs.get("source"), "USD source")
    out = as_path(ctx, params.get("out"), "proxy") if text_of(params.get("out")) else source.with_suffix(".proxy.usda")
    force = as_bool(params.get("force"), False)
    if force:
        check_destructive_target(out)
    return {
        "source": source,
        "out": out,
        "force": force,
        "target_reduction": _number(params.get("target_reduction"), float, "target_reduction"),
        "min_tris": _number(params.get("min_tris"), int, "min_tris"),
    }


def _simulate_proxy(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    args = _proxy_args(ctx, inputs, params)
    lines = [_line("proxy", f"genererait le proxy de {args['source']} vers {args['out']}", args["out"])]
    if not args["source"].is_file():
        lines.append(_line("warn", f"{args['source']} n'existe pas encore", args["source"]))
    return {"lines": lines, "outputs": {"proxy_path": str(args["out"]), "mesh_count": 0, "tri_count": 0}}


@flow_node(
    "flux.generate_proxy",
    "GenerateProxy",
    icon="Shrink",
    inputs=[
        _EXEC,
        port(
            "source",
            "path",
            "Asset USD source",
            "Source USD asset",
            "assets/char/hero/usd/asset_hero.usda",
            required=True,
        ),
    ],
    outputs=[
        *_EXITS,
        port("proxy_path", "path", "Layer proxy ecrit", "Written proxy layer"),
        port("mesh_count", "int", "Meshes traites", "Meshes processed", 12),
        port("tri_count", "int", "Triangles du proxy", "Proxy triangles", 4800),
    ],
    params=[
        port("out", "path", "Layer proxy (vide : <source>.proxy.usda)", "Proxy layer (empty: <source>.proxy.usda)"),
        port("target_reduction", "float", "Fraction de triangles retires", "Fraction of triangles removed", 0.9),
        port(
            "min_tris", "int", "Seuil sous lequel on ne decime pas", "Threshold under which nothing is decimated", 500
        ),
        port(
            "force",
            "bool",
            "Regenerer meme a jour (ecrase le proxy)",
            "Regenerate even when up to date (overwrites the proxy)",
            False,
            default=False,
        ),
    ],
    destructive={"param": "force", "equals": True},
    simulate=_simulate_proxy,
    shelf=85,
    aliases=["proxy", "decimer", "lod"],
    doc_fr="Cree un proxy decime (purpose=proxy) des meshes d'un USD, en Python (pas de Houdini, aucune licence).",
    doc_en="Creates a decimated proxy (purpose=proxy) of the meshes of a USD, in Python (no Houdini, no license).",
)
def generate_proxy(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    from flux_actions.runner import run_generate_proxy_action  # noqa: PLC0415

    args = _proxy_args(ctx, inputs, params)
    if not args["source"].is_file():
        raise NodeError(f"USD source introuvable : {args['source']}")
    logger = cast("logging.Logger", NodeLogger(ctx))
    out = run_generate_proxy_action(
        args["source"], args["out"], args["target_reduction"], args["min_tris"], args["force"], logger=logger
    )
    if out is None:
        raise NodeError(f"Generation du proxy echouee pour {args['source']} (voir le journal du node)")
    return {
        "proxy_path": out.get("proxy_path"),
        "mesh_count": int(out.get("meshes") or 0),
        "tri_count": int(out.get("tris_out") or 0),
    }


# -- flux.usd_check / usd_flatten ---------------------------------------------------

_USD_EXTS = (".usd", ".usda", ".usdc")


@flow_node(
    "flux.usd_check",
    "UsdCheck",
    icon="ShieldCheck",
    inputs=[
        _EXEC,
        port(
            "source",
            "path",
            "USD publie",
            "Published USD",
            "assets/char/hero/usd/asset_hero.usda",
            required=True,
        ),
    ],
    outputs=[
        *_EXITS,
        port("issues", "list[str]", "Ce qui ne va pas", "What is wrong"),
        port("count", "int", "Nombre de problemes", "Number of issues", 0),
        port("ok", "bool", "Aucun probleme", "No issue", True),
    ],
    shelf=86,
    aliases=["usd", "controle", "validate", "check"],
    doc_fr="Lance le controle USD de FLUX sur un USD publie et liste ce qui ne va pas. Lecture.",
    doc_en="Runs the FLUX USD check on a published USD and lists what is wrong. Read only.",
)
def usd_check(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    source = as_path(ctx, inputs.get("source"), "USD")
    if not source.is_file():
        raise NodeError(f"USD introuvable : {source}")
    out = _run_v1(ctx, "usd_check", {"source": str(source)})
    found: list[object] = out.get("issues") or []
    issues = [str(i) for i in found]
    return {"issues": issues, "count": len(issues), "ok": not issues}


def _flatten_args(ctx: NodeContext, inputs: Values, params: Values) -> tuple[Path, Path, bool]:
    source = as_path(ctx, inputs.get("source"), "USD source")
    dest = as_path(ctx, inputs.get("dest"), "USD aplati")
    if dest.suffix.lower() not in _USD_EXTS:
        raise NodeError(
            f"dest : extension USD attendue ({', '.join(_USD_EXTS)}), recu `{dest.name}`", code="E_PARAM_INVALID"
        )
    overwrite = as_bool(params.get("overwrite"), False)
    if dest.exists():
        if not overwrite:
            raise NodeError(f"Refus : `{dest}` existe deja (overwrite pour ecraser)", code="E_EXISTS")
        check_destructive_target(dest)
    return source, dest, overwrite


def _unresolved(source: Path) -> list[str]:
    """Asset paths the stage of *source* points to but that do not resolve (T1: a shot stage
    whose character LIVE was archived flattens without it, silently). Read only."""
    from pxr import UsdUtils  # noqa: PLC0415  heavy optional dependency  # pyright: ignore

    try:
        _layers, _assets, missing = UsdUtils.ComputeAllDependencies(str(source))  # pyright: ignore  # no types
    except Exception:  # noqa: BLE001 - an unreadable stage is reported by the flatten itself
        return []
    folders = plugged_ports().folders

    def portable(m: str) -> str:
        try:
            return folders.portable_path(m)
        except Exception:  # noqa: BLE001 - no FLUX_ROOT: keep the path
            return m

    return sorted({portable(str(m)).replace("\\", "/") for m in missing})  # pyright: ignore  # pxr values


def _simulate_flatten(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    source, dest, _overwrite = _flatten_args(ctx, inputs, params)
    text = f"aplatirait {source} vers {dest}" + (" (ecrase l'existant)" if dest.exists() else "")
    lines = [_line("flatten", text, dest)]
    missing: list[str] = []
    if not source.is_file():
        lines.append(_line("warn", f"{source} n'existe pas encore", source))
    else:
        missing = _unresolved(source)
        lines += [_line("warn", f"reference introuvable, absente du fichier aplati : {m}", m) for m in missing]
    return {"lines": lines, "outputs": {"path": str(dest), "missing": missing, "complete": not missing}}


@flow_node(
    "flux.usd_flatten",
    "UsdFlatten",
    icon="Layers",
    inputs=[
        _EXEC,
        port(
            "source",
            "path",
            "USD source",
            "Source USD",
            "shots/010/0010/usd/shot_010_0010.usda",
            required=True,
        ),
        port(
            "dest",
            "path",
            "USD aplati (.usda / .usdc)",
            "Flattened USD (.usda / .usdc)",
            "deliver/sh0010_flat.usdc",
            required=True,
        ),
    ],
    outputs=[
        *_EXITS,
        port("path", "path", "Fichier ecrit", "Written file"),
        port(
            "missing",
            "list[str]",
            "References introuvables, absentes du fichier aplati",
            "References that do not resolve, missing from the flattened file",
            ["assets/char/hero/usd/asset_hero.usda"],
        ),
        port("complete", "bool", "Toutes les references ont ete trouvees", "Every reference was found", True),
    ],
    params=[
        port("overwrite", "bool", "Ecraser dest s'il existe", "Overwrite dest when it exists", False, default=False)
    ],
    destructive={"param": "overwrite", "equals": True},
    simulate=_simulate_flatten,
    shelf=87,
    aliases=["flatten", "aplatir", "usd"],
    doc_fr="Aplatit un stage USD (couches, references, variantes) en un seul fichier. N'ecrase qu'avec overwrite.",
    doc_en="Flattens a USD stage (layers, references, variants) into one file. Overwrites only with overwrite.",
)
def usd_flatten(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    source, dest, _overwrite = _flatten_args(ctx, inputs, params)
    if not source.is_file():
        raise NodeError(f"USD source introuvable : {source}")
    out = _run_v1(ctx, "usd_flatten", {"source": str(source), "destination": str(dest)})
    missing = _unresolved(source)
    for m in missing:
        ctx.log(f"reference introuvable, absente du fichier aplati : {m}", "warn")
    return {"path": out.get("path") or str(dest), "missing": missing, "complete": not missing}


# -- flux.refresh_component / refresh_shot_stage ------------------------------------


def _refresh_args(ctx: NodeContext, inputs: Values, params: Values) -> tuple[Path, str, str]:
    folder = as_path(ctx, inputs.get("folder"), "dossier du publish")
    base = required_text(params.get("base"), "base")
    ext = text_of(params.get("ext")) or ".usd"
    return folder, base, ext if ext.startswith(".") else f".{ext}"


def _refresh_node(key: str, verb_fr: str) -> tuple[NodeFunction, NodeFunction]:
    def simulate(ctx: NodeContext, inputs: Values, params: Values) -> Values:
        folder, base, ext = _refresh_args(ctx, inputs, params)
        return {
            "lines": [_line("refresh", f"{verb_fr} depuis {folder} ({base}{ext})", folder)],
            "outputs": {"updated": True},
        }

    def body(ctx: NodeContext, inputs: Values, params: Values) -> Values:
        folder, base, ext = _refresh_args(ctx, inputs, params)
        if not folder.is_dir():
            raise NodeError(f"Dossier du publish introuvable : {folder}")
        out = _run_v1(ctx, key, {"folder": str(folder), "base": base, "ext": ext})
        return {"updated": bool(out.get("updated"))}

    return simulate, body


_REFRESH_PORTS: dict[str, Any] = dict(
    inputs=[
        _EXEC,
        port(
            "folder", "dir", "Dossier du publish", "Publish folder", "assets/char/hero/geo/modeling/main", required=True
        ),
    ],
    outputs=[*_EXITS, port("updated", "bool", "Quelque chose a ete mis a jour", "Something was updated", True)],
    params=[
        port(
            "base",
            "str",
            "Nom de base du publish",
            "Publish base name",
            "demo_char_hero_geo_modeling_main",
            required=True,
        ),
        port("ext", "str", "Extension", "Extension", ".usd", default=".usd"),
    ],
)

_sim_component, _body_component = _refresh_node("refresh_component", "mettrait a jour le component")
refresh_component = flow_node(
    "flux.refresh_component",
    "RefreshComponent",
    icon="RefreshCcw",
    **_REFRESH_PORTS,
    effect=True,
    simulate=_sim_component,
    shelf=88,
    aliases=["component", "usd asset", "mettre a jour"],
    doc_fr="Met a jour le component USD de l'asset depuis un dossier de publish, comme apres un publish.",
    doc_en="Updates the asset USD component from a publish folder, like after a publish.",
)(_body_component)

_sim_stage, _body_stage = _refresh_node("refresh_shot_stage", "assemblerait le plan")
refresh_shot_stage = flow_node(
    "flux.refresh_shot_stage",
    "RefreshShotStage",
    icon="RefreshCcw",
    **_REFRESH_PORTS,
    effect=True,
    simulate=_sim_stage,
    shelf=89,
    aliases=["stage", "shot stage", "usd plan"],
    doc_fr="Assemble le fichier USD du plan, ou des plans de la sequence, depuis un dossier de publish.",
    doc_en="Assembles the USD file of the shot, or of the shots of the sequence, from a publish folder.",
)(_body_stage)


# -- flux.refuse_publish (P8) -------------------------------------------------------
# The "before publish" of a team (01 §13): placed before the black box of publish_<soft>,
# it stops the run with the team's message. publish_runner.py reads the verdict from the
# probe of the run context (publish_records.PROBE_KEY) and hands the message to the Publisher
# as is; a refusal never falls back to v1. No hook in publish_core.


def _refuse_message(inputs: Values) -> str:
    text = str(inputs.get("message") or "").strip()
    if not text:
        raise NodeError("RefusePublish attend `message` : la raison montree a l'artiste")
    return text


def _simulate_refuse(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    return {"lines": [_line("refuse", f"refuserait le publish : {_refuse_message(inputs)}")], "outputs": {}}


@flow_node(
    "flux.refuse_publish",
    "RefusePublish",
    icon="ShieldX",
    inputs=[
        _EXEC,
        port(
            "message",
            "str",
            "Raison montree a l'artiste dans le Publisher",
            "Reason shown to the artist in the Publisher",
            "Le nom ne suit pas la nomenclature",
            required=True,
        ),
    ],
    outputs=[],
    effect=True,
    simulate=_simulate_refuse,
    shelf=90,
    aliases=["refuser", "bloquer", "avant publish", "verification", "refuse"],
    doc_fr='Arrete le publish avec un message (verdict "refuse") : a placer avant le node publish du flow '
    "publish_<soft>, derriere un If de verification. Rien n'est publie.",
    doc_en='Stops the publish with a message ("refused" verdict): place it before the publish node of the '
    "publish_<soft> flow, behind a check If. Nothing is published.",
)
def refuse_publish(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    message = _refuse_message(inputs)
    probe: object = (ctx.context or {}).get(PROBE_KEY)
    if isinstance(probe, dict):
        verdict = cast("Values", probe)
        if not verdict.get("core_started"):
            verdict["refused"] = message
    raise NodeError(message, code=REFUSED_CODE)
