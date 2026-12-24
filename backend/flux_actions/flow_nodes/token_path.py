"""token_path.py — data.token_path: a project path composed from the tokens, with the same folders as the
Publisher (ADR 0097, flux_naming.layout):
  entity  = assets/{type}/{name} | shots/[{ep}/]{seq}/{shot}
  publish = {entity}/{step}/{task}/{variant}  (holds vNNN/ and live/)
  live    = the file live/<base>_live.<ext> points at (publish_layout.find_live_file)
The episode of a shot comes from its seq token; task defaults to the step's default task.
"""

from __future__ import annotations

from pathlib import Path

from core import tokens_store
from core.publish_store import live_pointer
from core.publish_store.publish_layout import find_live_file
from flux_flows.nodes.contract import NodeContext, NodeError
from flux_flows.nodes.registry import flow_node, port
from flux_naming import layout
from flux_naming.constants import DEFAULT_VARIANT
from flux_naming.naming import build_filename, format_token, get_base_name, project_token
from flux_naming.tokens import default_task, ep_of_seq, type_of_name

from flux_actions.flow_nodes.pipeline import Values, flow_project

TOKEN_PATH_MODES = ("asset", "shot")
TOKEN_PATH_LEVELS = ("publish", "live", "entity")


def _token(value: object) -> str:
    return "" if value is None else format_token(str(value).strip())


def _need(value: str, name: str, mode: str) -> str:
    if not value:
        raise NodeError(f"TokenPath ({mode}) attend `{name}`", code="E_PARAM_INVALID")
    return value


def _seq_shot(values: Values) -> tuple[str, str]:
    """seq and shot; a shot token key "010/0010" gives both."""
    seq = _token(values.get("seq"))
    shot_text = "" if values.get("shot") is None else str(values.get("shot")).strip().replace("\\", "/")
    if "/" in shot_text:
        head, _, shot_text = shot_text.rpartition("/")
        seq = seq or _token(head)
    return _need(seq, "seq", "shot"), _need(_token(shot_text), "shot", "shot")


def _token_entity(project: Path, tokens: Values, values: Values) -> tuple[Values, Path]:
    """(parse_filename-shaped tokens, entity folder) of the node values."""
    mode = str(values.get("mode") or "asset").strip().lower()
    toks: Values = {"project": project_token(project), "is_shot": mode == "shot"}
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


def _token_folders(project: Path, tokens: Values, values: Values) -> tuple[Path, Path, str]:
    """(entity folder, publish folder, base name) for the token values."""
    toks, entity = _token_entity(project, tokens, values)
    level = str(values.get("level") or "publish").strip().lower()
    if level == "entity":
        return entity, entity, ""
    mode = "shot" if toks["is_shot"] else "asset"
    step = _need(_token(values.get("step")), "step", mode)
    task = _token(values.get("task")) or default_task(tokens, step, toks["is_shot"])
    toks.update(step=step, task=task, variant=_token(values.get("variant")) or DEFAULT_VARIANT)
    return entity, layout.variant_dir(project, toks), get_base_name(build_filename(toks))


@flow_node(
    "data.token_path",
    "TokenPath",
    icon="Waypoints",
    outputs=[
        port(
            "path",
            "path",
            "Chemin resolu (dossier du publish, fichier live ou dossier de l'entite)",
            "Resolved path (publish folder, live file or entity folder)",
            "D:/FLUX/DOSSIER_PROJETS/demo/assets/char/hero/geo/modeling/main",
        ),
        port(
            "dir",
            "dir",
            "Le meme chemin si c'est un dossier existant, sinon vide",
            "The same path when it is an existing folder, else empty",
        ),
        port("exists", "bool", "Le chemin existe", "The path exists", True),
    ],
    params=[
        port(
            "mode",
            "str",
            "asset (type, nom) ou shot (sequence, plan) : change les entrees du node",
            "asset (type, name) or shot (sequence, shot): changes the inputs of the node",
            "asset",
            default="asset",
            choices=TOKEN_PATH_MODES,
            labels={
                "asset": ("Asset (type, nom)", "Asset (type, name)"),
                "shot": ("Shot (sequence, plan)", "Shot (sequence, shot)"),
            },
        ),
        port("project", "str", "Projet (vide : celui du flow)", "Project (empty: the flow's one)", "demo"),
        port(
            "type",
            "str",
            "Type de l'asset (token type : char, props...) ; vide : celui du nom",
            "Asset type (type token: char, props...); empty: the name's one",
            "char",
            tokens="type",
            when={"mode": ["asset"]},
        ),
        port(
            "name",
            "str",
            "Nom de l'asset (token name)",
            "Asset name (name token)",
            "hero",
            tokens="name",
            when={"mode": ["asset"]},
        ),
        port(
            "seq", "str", "Sequence (token seq)", "Sequence (seq token)", "010", tokens="seq", when={"mode": ["shot"]}
        ),
        port(
            "shot",
            "str",
            "Plan (token shot, 010/0010 accepte)",
            "Shot (shot token, 010/0010 accepted)",
            "0010",
            tokens="shot",
            when={"mode": ["shot"]},
        ),
        port(
            "step",
            "str",
            "Step (token step ou step_shot : geo, rig, anim...)",
            "Step (step or step_shot token: geo, rig, anim...)",
            "geo",
        ),
        port(
            "task",
            "str",
            "Task (vide : la task par defaut du step)",
            "Task (empty: the step's default task)",
            "modeling",
        ),
        port("variant", "str", "Variante (main par defaut)", "Variant (main by default)", "main", default="main"),
        port(
            "level",
            "str",
            "publish (dossier du publish), live (fichier live) ou entity (dossier de l'asset ou du plan)",
            "publish (publish folder), live (live file) or entity (asset or shot folder)",
            "publish",
            default="publish",
            choices=TOKEN_PATH_LEVELS,
        ),
        port(
            "ext",
            "str",
            "Format du live (level live ; vide : le premier trouve)",
            "Format of the live (level live; empty: the first found)",
            "usd",
            when={"level": ["live"]},
        ),
    ],
    shelf=19,
    aliases=["tokens", "chemin tokens", "publish path", "chemin publish", "dossier publish"],
    doc_fr="Compose un chemin du projet avec les tokens (type, nom, sequence, plan, step, task, variante), "
    "comme le Publisher : dossier du publish, fichier live ou dossier de l'entite. Lecture.",
    doc_en="Builds a project path from the tokens (type, name, sequence, shot, step, task, variant), like the "
    "Publisher: publish folder, live file or entity folder. Read only.",
)
def token_path(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    values = {**params, **inputs}
    _name, project = flow_project(ctx, values.get("project"))
    for name, allowed in (("mode", TOKEN_PATH_MODES), ("level", TOKEN_PATH_LEVELS)):
        got = str(values.get(name) or allowed[0]).strip().lower()
        if got not in allowed:
            raise NodeError(f"{name} inconnu '{got}' ({', '.join(allowed)})", code="E_PARAM_INVALID")
    entity, folder, base = _token_folders(project, tokens_store.load_tokens(project), values)
    level = str(values.get("level") or "publish").strip().lower()
    path = entity if level == "entity" else folder
    if level == "live":
        ext = str(values.get("ext") or "").strip().lstrip(".").lower()
        found = find_live_file(folder, base, ext or None)
        if found is not None:
            path = Path(found)
        elif ext:
            path = live_pointer.live_path(folder, base, f".{ext}")
        else:
            return {"path": "", "dir": "", "exists": False}
    return {"path": path.as_posix(), "dir": path.as_posix() if path.is_dir() else "", "exists": path.exists()}
