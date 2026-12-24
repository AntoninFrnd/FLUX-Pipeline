"""Where the assembled asset is: one file per assembly, with no version of its own.

It reads the live file of each department, so the version of an asset is the version of its departments. No USD library
is needed to find it.
"""

from __future__ import annotations

from pathlib import Path

from core.tokens_store import load_tokens
from flux_naming import layout
from flux_naming.constants import PRODUCT_COMPONENT
from flux_naming.naming import FileTokens, build_product_filename, get_base_name, project_token
from flux_naming.tokens import type_of_name

MAIN_ASSEMBLY = "main"


def asset_tokens(project: Path, name: str) -> FileTokens:
    """The name slots of the asset *name*. Raises ValueError when the project does not know it."""
    asset_type = type_of_name(load_tokens(project), name)
    if asset_type is None:
        raise ValueError(f"unknown asset in {project.name}: {name}")
    return {"project": project_token(project), "type": asset_type, "name": name}


def component_file(project: Path, asset: FileTokens) -> Path:
    """Where the component of *asset* is written, there or not."""
    base = get_base_name(build_product_filename(asset, PRODUCT_COMPONENT))
    folder = layout.product_dir(project, asset, PRODUCT_COMPONENT) / MAIN_ASSEMBLY
    return folder / f"{base}_{MAIN_ASSEMBLY}.usda"


def find_component(project: Path, name: str) -> Path | None:
    """The component of the asset *name*, None when it is unknown or not assembled yet."""
    try:
        file = component_file(project, asset_tokens(project, name))
    except ValueError:
        return None
    return file if file.is_file() else None


def asset_of_component(project: Path, file: Path) -> str | None:
    """The asset whose component is *file*, None for any other file."""
    # <asset>/usd/component/<assembly>/<file>
    folders = file.resolve().parents
    if len(folders) < 4:
        return None
    name = folders[3].name
    found = find_component(project, name)
    return name if found is not None and found.resolve() == file.resolve() else None
