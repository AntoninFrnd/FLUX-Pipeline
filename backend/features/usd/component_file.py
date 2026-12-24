"""Where the assembled files are: one per asset, decor and shot, with no version of its own.

It reads the live file of each department, so the version of an asset is the version of its departments. No USD library
is needed to find it.
"""

from __future__ import annotations

from pathlib import Path

from core.tokens_store import load_tokens
from flux_naming import layout
from flux_naming.constants import DECOR_TYPE
from flux_naming.naming import FileTokens, project_token
from flux_naming.tokens import ep_of_seq, shot_key, type_of_name


def asset_tokens(project: Path, name: str) -> FileTokens:
    """The name slots of the asset *name*. Raises ValueError when the project does not know it."""
    asset_type = type_of_name(load_tokens(project), name)
    if asset_type is None:
        raise ValueError(f"unknown asset in {project.name}: {name}")
    return {"project": project_token(project), "type": asset_type, "name": name}


def find_component(project: Path, name: str) -> Path | None:
    """The component of the asset *name*, None when it is unknown, a decor, or not assembled yet."""
    try:
        asset = asset_tokens(project, name)
    except ValueError:
        return None
    if asset["type"] == DECOR_TYPE:
        return None
    file = layout.usd_entry_file(project, asset)
    return file if file.is_file() else None


def shot_tokens(project: Path, sequence: str, shot: str) -> FileTokens:
    """The name slots of the shot. Raises ValueError when the project does not know it."""
    tokens = load_tokens(project)
    if shot_key(sequence, shot) not in tokens["shot"]:
        raise ValueError(f"unknown shot in {project.name}: {sequence}/{shot}")
    return {"project": project_token(project), "ep": ep_of_seq(tokens, sequence), "seq": sequence, "shot": shot}


def entity_of_file(project: Path, file: Path) -> FileTokens | None:
    """The name slots of the asset, the decor or the shot whose assembled file is *file*, None for any other file."""
    file = file.resolve()
    # <sequence>/<shot>/usd/<file>, <type>/<name>/usd/<file>
    folders = file.parents
    if len(folders) < 3:
        return None
    try:
        if file.name.startswith("shot_"):
            entity = shot_tokens(project, folders[2].name, folders[1].name)
        else:
            entity = asset_tokens(project, folders[1].name)
    except ValueError:
        return None
    return entity if layout.usd_entry_file(project, entity).resolve() == file else None
