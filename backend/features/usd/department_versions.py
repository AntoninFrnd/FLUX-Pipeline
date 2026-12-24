"""The versions of the departments of an asset: where they are, and which ones each version was made on.

A rig is painted on one version of the model, a look on one version of the model and of the rig. The published file
carries it in its own metadata, so that it stays true when the file is copied or held.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from core.publish_store import publish_layout
from core.tokens_store import load_tokens
from flux_naming import layout
from flux_naming.naming import FileTokens, build_filename, get_base_name, parse_version
from flux_naming.tokens import default_task, type_of_name
from flux_runtime.logs import get_logger
from flux_usd import UsdFileError
from pxr import Sdf, Tf

from features.usd.component_file import asset_tokens

log = get_logger(__name__)

USD_FORMAT = "usd"

# The step where each department of the asset publishes.
STEPS = {"geometry": "geo", "rig": "rig", "groom": "groom", "look": "shading"}

# What each department is made on. The model comes first, on nothing.
_SOURCES = {"rig": ("geometry",), "look": ("geometry", "rig"), "groom": ("geometry", "rig")}

# customLayerData of a version: {"flux_made_on": {"geometry": "v003"}}
_MADE_ON = "flux_made_on"


def is_known_asset(project: Path, name: str) -> bool:
    return type_of_name(load_tokens(project), name) is not None


def department_line(project: Path, asset: FileTokens, department: str) -> tuple[Path, str]:
    """The folder that holds the versions of *department*, and the base of their names."""
    step = STEPS[department]
    tokens = {**asset, "step": step, "task": default_task(load_tokens(project), step)}
    return layout.variant_dir(project, tokens), get_base_name(build_filename(tokens))


def base_in_asset(project: Path, name: str, step: str) -> str | None:
    """The base of the only publish of *step* that the asset *name* reads, None for a step that it does not read.

    Another task or variant of the same step is published beside it, and stays out of the asset.
    """
    for department, department_step in STEPS.items():
        if department_step == step:
            return department_line(project, asset_tokens(project, name), department)[1]
    return None


def version_file(project: Path, asset: FileTokens, department: str, version: str) -> Path | None:
    """The file of *version*, None when it is gone."""
    folder, base = department_line(project, asset, department)
    return publish_layout.find_version_file(folder, base, version, USD_FORMAT)


def find_made_on(project: Path, name: str, department: str, loaded: Iterable[str]) -> dict[str, str]:
    """The versions that *department* is made on, among the files *loaded* in the scene of the artist.

    A source is left out when the scene has none of its versions, or several: nothing tells which one counted.
    """
    asset = asset_tokens(project, name)
    files = {path.resolve() for path in map(Path, loaded)}
    made_on: dict[str, str] = {}
    for source in _SOURCES.get(department, ()):
        folder = department_line(project, asset, source)[0].resolve()
        versions: list[str] = []
        for file in files:
            version = file.parent.name
            # The scene also reads the `live/` pointer, which names no version.
            if file.parent.parent != folder or parse_version(version) is None:
                continue
            published = version_file(project, asset, source, version)
            if published is not None and published.resolve() == file:
                versions.append(version)
        if len(versions) == 1:
            made_on[source] = versions[0]
    return made_on


def write_made_on(file: Path, made_on: dict[str, str]) -> None:
    """Write in *file*, not published yet, the versions it was made on. Raises UsdFileError."""
    try:
        layer = Sdf.Layer.OpenAsAnonymous(str(file))
        layer.customLayerData = {**layer.customLayerData, _MADE_ON: made_on}
        layer.Export(str(file))
    except Tf.ErrorException as exc:
        raise UsdFileError(f"{file} cannot be written: {exc}") from exc


def read_made_on(file: Path) -> dict[str, str]:
    """The versions that the published *file* was made on, empty when it does not say."""
    try:
        layer = Sdf.Layer.OpenAsAnonymous(str(file), metadataOnly=True)
    except Tf.ErrorException as exc:
        log.warning("Unreadable version %s: %s", file, exc)
        return {}
    return dict(layer.customLayerData.get(_MADE_ON, {}))
