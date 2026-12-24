"""Copy a shot for the farm, in a version folder of its own: `<shot>/usd/stage/v003/`.

The files of a shot read `live/`, which moves at each publish: a render that lasts would mix two versions. The copy
holds every file that FLUX assembles, the shot, its casting and its assets, side by side, and reads the published
versions themselves. It also carries render settings with the camera of the shot, for the renderers that the shot has
no settings for.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from core.publish_store import live_pointer, publish_layout
from core.publish_store.usd_pointer import read_layer_flux
from flux_naming import layout
from flux_naming.constants import LIVE_LABEL, PRODUCT_STAGE
from flux_naming.naming import build_product_filename, format_version, get_base_name, is_version_label
from flux_usd import UsdFileError
from pxr import Sdf, Tf, UsdUtils

from features.usd._shot_lines import find_shot_file, shot_tokens
from features.usd.shot_assembly import assemble_shot
from features.usd_assembler import shot_render

_LAYER_EXTENSIONS = (".usd", ".usda", ".usdc")


def write_farm_copy(project: Path, sequence: str, shot: str, *, user: str = "", frozen: bool = True) -> dict[str, Any]:
    """Assemble the shot, then copy it: `{"entry", "version", "warnings"}`, no entry when the shot has no file.

    Without *frozen* the copy still reads `live/`: a job planned for later freezes it when it starts. Raises like
    `assemble_shot`, and UsdFileError when the copy cannot be written.
    """
    report = assemble_shot(project, sequence, shot)
    warnings = [f"{finding.where}: {finding.message}".removeprefix(": ") for finding in report.findings]
    source = find_shot_file(project, sequence, shot)
    if not source.is_file():
        return {"entry": None, "version": None, "warnings": warnings}

    entity = shot_tokens(project, sequence, shot)
    parent = layout.product_dir(project, entity, PRODUCT_STAGE)
    base = get_base_name(build_product_filename(entity, PRODUCT_STAGE))
    number = publish_layout.reserve_layered_version(parent, base)
    version = format_version(number)
    entry = layout.product_file(project, entity, PRODUCT_STAGE, version)
    try:
        _Copy(entry.parent, frozen).write(source, entry.name)
        _add_render_settings(project, source, entry, sequence, shot, warnings)
    except (Tf.ErrorException, OSError) as exc:
        shutil.rmtree(entry.parent, ignore_errors=True)
        raise UsdFileError(f"{entry} cannot be written: {exc}") from exc
    live_pointer.finish_version(entry.parent, live_pointer.LAYERED)
    return {"entry": entry, "version": version, "warnings": warnings}


def render_name(project: Path, sequence: str, shot: str) -> str:
    """The name of the images of the shot: `demo_sq010_sh0020`."""
    base = get_base_name(build_product_filename(shot_tokens(project, sequence, shot), PRODUCT_STAGE))
    return base.removesuffix(f"_{PRODUCT_STAGE}")


def farm_settings(file: Path, renderer: str) -> str:
    """The path of the render settings of *renderer* in the copy of a shot."""
    path = shot_render.settings_path(renderer)
    layer = Sdf.Layer.FindOrOpen(str(_render_file(file)))
    return path if layer is not None and layer.GetPrimAtPath(path) else ""


# ── Copy ───────────────────────────────────────────────────────────────────────


class _Copy:
    """The files copied side by side in one folder."""

    def __init__(self, folder: Path, frozen: bool) -> None:
        self._folder = folder
        self._frozen = frozen
        self._names: dict[Path, str] = {}

    def write(self, source: Path, name: str) -> None:
        """Copy *source* under *name*, and every assembled file that it reads."""
        self._names[source] = name
        layer = Sdf.Layer.OpenAsAnonymous(str(source))

        def redirect(path: str) -> str:
            return self._redirect(source.parent, path)

        UsdUtils.ModifyAssetPaths(layer, redirect)
        layer.Export(str(self._folder / name))

    def _redirect(self, home: Path, path: str) -> str:
        """What the copy reads in place of *path*, written in a file of the folder *home*."""
        if not path:
            return path
        target = Path(os.path.normpath(home / path))
        if _is_assembled(target):
            if target not in self._names:
                self.write(target, self._free_name(target))
            return f"./{self._names[target]}"
        if self._frozen and target.parent.name == LIVE_LABEL:
            target = _version_of(target)
        return _relative(target, self._folder)

    def _free_name(self, source: Path) -> str:
        """The casting of a shot and an asset may have files of one name."""
        name = f"{source.stem}.usda"
        number = 2
        while name in self._names.values():
            name = f"{source.stem}_{number}.usda"
            number += 1
        return name


def _is_assembled(file: Path) -> bool:
    """True for a file that FLUX writes again at each change. The published ones are in `v003/` or `live/`."""
    return file.suffix in _LAYER_EXTENSIONS and not is_version_label(file.parent.name) and file.is_file()


def _version_of(live_file: Path) -> Path:
    """The version that *live_file* points to now, itself when it does not say."""
    target = (read_layer_flux(live_file) or {}).get("target")
    version = Path(os.path.normpath(live_file.parent / target)) if target else live_file
    return version if version.is_file() else live_file


def _relative(file: Path, folder: Path) -> str:
    try:
        return Path(os.path.relpath(file, folder)).as_posix()
    except ValueError:  # Another drive.
        return file.as_posix()


# ── Render settings ────────────────────────────────────────────────────────────


def _render_file(entry: Path) -> Path:
    return entry.with_name(f"{entry.stem}_render.usda")


def _add_render_settings(
    project: Path, source: Path, entry: Path, sequence: str, shot: str, warnings: list[str]
) -> None:
    """Stack default settings below everything: those that the shot already has win."""
    render = shot_render.plan(project, sequence, shot, [source], warnings)
    shot_render.write_layer(_render_file(entry), render_name(project, sequence, shot), render)

    layer = Sdf.Layer.FindOrOpen(str(entry))
    layer.subLayerPaths.append(f"./{_render_file(entry).name}")
    layer.pseudoRoot.SetInfo("renderSettingsPrimPath", shot_render.settings_path(shot_render.DEFAULT_SETTINGS))
    layer.Save()
