"""Where the folder of a planning entity is (ADR 0097 layout, flux_naming.layout), from the project's tokens.

asset : assets/{type}/{name}           (type from the name token when not given)
seq   : shots/[{ep}/]{seq}             (episode from the seq token)
shot  : shots/[{ep}/]{seq}/{shot}
step / task root: {entity}/{step}[/{task}], where the /ref zone of a step lives
"""

from __future__ import annotations

from pathlib import Path

from flux_naming import layout
from flux_naming.naming import format_token
from flux_naming.tokens import ep_of_seq, type_of_name

from flux_production.core.ports import Tokens

# Token sections that own a folder (tokens.json holds no path: the folder comes from the layout).
FOLDER_SECTIONS = ("name", "seq", "shot")


def normalize_rel(rel: str) -> str:
    """*rel* with forward slashes and no leading / trailing slash."""
    return (rel or "").replace("\\", "/").strip("/")


def resolve_entity_rel(
    project_path: Path,
    tokens: Tokens,
    kind: str,
    type_: str = "",
    name: str = "",
    seq: str = "",
    shot: str = "",
) -> str | None:
    """Project-relative folder of a planning entity (*kind* asset, seq or shot), or None."""
    asset_name, seq_name, shot_name = format_token(name), format_token(seq), format_token(shot)

    if kind == "asset":
        asset_type = format_token(type_) or type_of_name(tokens, asset_name) or ""
        if not asset_name or not asset_type:
            return None
        return layout.rel_posix(project_path, layout.asset_root(project_path, asset_type, asset_name))

    if kind == "seq" and seq_name:
        episode = ep_of_seq(tokens, seq_name)
        return layout.rel_posix(project_path, layout.seq_root(project_path, seq_name, episode))

    if kind == "shot" and seq_name and shot_name:
        episode = ep_of_seq(tokens, seq_name)
        return layout.rel_posix(project_path, layout.shot_root(project_path, seq_name, shot_name, episode))

    return None


def resolve_step_root(
    project_path: Path,
    tokens: Tokens,
    kind: str,
    type_: str = "",
    name: str = "",
    seq: str = "",
    shot: str = "",
    step: str = "",
    task: str = "",
) -> str:
    """Project-relative root of a step / task, where its /ref zone lives.

    A sequence-level step (no shot) sits under the sequence folder.
    """
    step, task = format_token(step), format_token(task)

    if kind in ("shot", "seq"):
        seq_name, shot_name = format_token(seq), format_token(shot)
        episode = ep_of_seq(tokens, seq_name)
        if shot_name:
            root = layout.shot_root(project_path, seq_name, shot_name, episode)
        else:
            root = layout.seq_root(project_path, seq_name, episode)
    else:
        asset_name = format_token(name)
        asset_type = format_token(type_) or type_of_name(tokens, asset_name) or ""
        root = layout.asset_root(project_path, asset_type, asset_name)

    if step:
        root = root / step
        if task:
            root = root / task
    return layout.rel_posix(project_path, root)


def token_keys_under(project_path: Path, tokens: Tokens, rel: str) -> list[tuple[str, str]]:
    """(section, key) of every name / seq / shot token whose folder is *rel* or inside it.

    A name token without a type has no folder and never matches.
    """
    root = normalize_rel(rel)
    if not root:
        return []

    found: list[tuple[str, str]] = []
    for section in FOLDER_SECTIONS:
        for key in list(tokens.get(section) or {}):
            folder = _token_folder(project_path, tokens, section, key)
            if folder is None:
                continue
            folder_rel = layout.rel_posix(project_path, folder)
            if folder_rel == root or folder_rel.startswith(root + "/"):
                found.append((section, key))
    return found


def _token_folder(project_path: Path, tokens: Tokens, section: str, key: str) -> Path | None:
    if section == "name":
        asset_type = tokens["name"][key]
        return layout.asset_root(project_path, asset_type, key) if asset_type else None

    if section == "seq":
        return layout.seq_root(project_path, key, ep_of_seq(tokens, key))

    seq_name, _, shot_name = key.partition("/")
    return layout.shot_root(project_path, seq_name, shot_name, ep_of_seq(tokens, seq_name))
