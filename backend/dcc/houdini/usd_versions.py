"""Keep a Houdini scene on the USD versions it was made with.

The nodes of a scene read `live/`, which follows every publish. Freezing the scene writes the versions it reads now in
a file beside it, `<scene>.usd_versions.json`. The USD resolver of FLUX (`bricks/flux_usd/resolver`) opens those
versions instead; without it the scene opens all the same, on `live/`.

The autostart installs this file alone in the scripts folder of Houdini: it imports nothing from FLUX.
"""

# pxr and hou ship no type stubs.
# pyright: reportMissingTypeStubs=false, reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownParameterType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import hou

if TYPE_CHECKING:
    from pxr import Ar, Sdf

PINS_VARIABLE = "FLUX_USD_PINS"
PINS_SUFFIX = ".usd_versions.json"
RESOLVER_PLUGIN = "fluxPinsResolver"
LIVE_FOLDER = "live"

Pins = dict[Path, Path]
"""The version file to open for each live file."""


@dataclass(frozen=True)
class FreezeReport:
    pins: Pins
    left_on_live: list[Path]
    """The live files that do not say which version they are."""


def watch_scenes() -> None:
    """Follow the scenes of this session, the open one included."""
    if sys.__dict__.get("_flux_usd_versions_watched"):
        return
    sys.__dict__["_flux_usd_versions_watched"] = True
    hou.hipFile.addEventCallback(_on_scene_event)
    _open_scene_pins()


def freeze_scene() -> FreezeReport:
    """Keep the scene on what it shows now. What was frozen before stays where it was.

    Raises ValueError when the scene was never saved or reads another drive, OSError when the file cannot be written.
    """
    pins_file = _scene_pins_file()
    pins = _read_active_pins()
    left_on_live: list[Path] = []
    for live in _find_live_files():
        if live in pins:
            continue
        version = _read_version(live)
        if version:
            pins[live] = version
        else:
            left_on_live.append(live)

    write_pins(pins_file, pins)
    use_pins(pins_file)
    return FreezeReport(pins, left_on_live)


def update_scene() -> FreezeReport:
    """Move the scene to the newest versions, and keep it there. On an error it stays as it was. Raises like freeze."""
    before = os.environ.get(PINS_VARIABLE, "")
    use_pins(None)
    try:
        return freeze_scene()
    except (ValueError, OSError):
        use_pins(Path(before) if before else None)
        raise


def release_scene() -> None:
    """Let the scene follow `live/` again."""
    pins_file = _scene_pins_file()
    if pins_file.is_file():
        write_pins(pins_file, {})
    use_pins(None)


def read_pins(pins_file: Path) -> Pins:
    """Raises ValueError when the file is not a pins file, OSError when it cannot be read."""
    try:
        written = json.loads(pins_file.read_text(encoding="utf-8"))["pins"]
        return {_full(pins_file, live): _full(pins_file, version) for live, version in written.items()}
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{pins_file} is not a readable pins file: {exc}") from exc


def write_pins(pins_file: Path, pins: Pins) -> None:
    """The paths are written from the folder of the file, so that a project can move."""
    folder = pins_file.parent
    written = {_relative(live, folder): _relative(version, folder) for live, version in sorted(pins.items())}
    temporary = pins_file.with_suffix(".tmp")
    temporary.write_text(json.dumps({"pins": written}, indent=2) + "\n", encoding="utf-8")
    temporary.replace(pins_file)


def use_pins(pins_file: Path | None) -> None:
    """Open the versions of *pins_file* in this session, or the live ones, also in the stages already open."""
    from pxr import Ar  # noqa: PLC0415 - only a scene with USD loads it

    os.environ[PINS_VARIABLE] = str(pins_file) if pins_file else ""
    resolver = Ar.GetResolver()
    resolver.RefreshContext(resolver.GetCurrentContext())
    _reload_moved_layers(resolver)


def has_resolver() -> bool:
    """False when this Houdini cannot open frozen versions: it shows `live/`."""
    from pxr import Ar, Plug  # noqa: PLC0415 - only a scene with USD loads it

    Ar.GetResolver()  # loads the plugin when nothing asked for a path yet
    plugin = Plug.Registry().GetPluginWithName(RESOLVER_PLUGIN)
    return plugin is not None and plugin.isLoaded


def _on_scene_event(event: hou.EnumValue) -> None:
    if event == hou.hipFileEventType.AfterLoad:
        _open_scene_pins()
    elif event == hou.hipFileEventType.AfterClear and hou.hipFile.isNewFile():
        _leave_pins()
    elif event == hou.hipFileEventType.AfterSave:
        _follow_saved_scene()


def _open_scene_pins() -> None:
    pins_file = _scene_pins_file() if _is_saved() else None
    if not pins_file or not pins_file.is_file():
        _leave_pins()
        return
    try:
        pins = read_pins(pins_file)
    except (ValueError, OSError) as exc:
        _leave_pins()
        _warn(f"Versions USD figées illisibles, la scène suit live : {exc}")
        return

    use_pins(pins_file)
    missing = [version.name for version in pins.values() if not version.is_file()]
    if pins and not has_resolver():
        _warn("Cette scène a des versions USD figées, mais le resolver FLUX n'est pas chargé : elle affiche live.")
    elif missing:
        _warn(f"Versions USD figées introuvables : {', '.join(missing)}")


def _leave_pins() -> None:
    # A session that never froze anything does not load USD for it.
    if os.environ.get(PINS_VARIABLE):
        use_pins(None)


def _follow_saved_scene() -> None:
    """A scene saved under another name keeps its versions."""
    active = os.environ.get(PINS_VARIABLE, "")
    pins_file = _scene_pins_file()
    if active and _key(Path(active)) == _key(pins_file):
        return
    if not active and not pins_file.is_file():
        return
    try:
        # Without versions of its own, the scene does not take those of the one it replaces.
        write_pins(pins_file, _read_active_pins())
    except (ValueError, OSError) as exc:
        _warn(f"Les versions USD figées n'ont pas suivi la scène : {exc}")
        return
    if active:
        use_pins(pins_file)


def _read_active_pins() -> Pins:
    active = os.environ.get(PINS_VARIABLE, "")
    return read_pins(Path(active)) if active else {}


def _is_saved() -> bool:
    return not hou.hipFile.isNewFile()


def _scene_pins_file() -> Path:
    if not _is_saved():
        raise ValueError("Enregistre la scène d'abord : ses versions s'écrivent à côté d'elle.")
    return Path(os.path.abspath(hou.hipFile.path()) + PINS_SUFFIX)


def _find_live_files() -> list[Path]:
    """Every live file that the LOP networks of the scene read, the variants that are not selected included."""
    from pxr import UsdUtils  # noqa: PLC0415 - only a scene with USD loads it

    found: set[Path] = set()
    visited: set[str] = set()
    for file in _find_used_files():
        if file in visited:
            continue
        layers, _assets, _missing = UsdUtils.ComputeAllDependencies(file)
        for layer in layers:
            visited.add(layer.identifier)
            path = _layer_path(layer)
            if path and path.parent.name == LIVE_FOLDER:
                found.add(path)
    return sorted(found)


def _find_used_files() -> Iterable[str]:
    files: dict[str, None] = {}
    for network in _find_lop_networks(hou.node("/")):
        shown = network.displayNode()
        stage = shown.stage() if shown else None
        for layer in stage.GetUsedLayers() if stage else ():
            if _layer_path(layer):
                files[layer.identifier] = None
    return files


def _find_lop_networks(root: hou.Node) -> Iterable[hou.Node]:
    for node in root.allSubChildren(recurse_in_locked_nodes=False):
        category = node.childTypeCategory()
        if category == hou.lopNodeTypeCategory() and node.type().category() != category:
            yield node


def _read_version(live: Path) -> Path | None:
    from pxr import Sdf  # noqa: PLC0415 - only a scene with USD loads it

    layer = Sdf.Layer.FindOrOpen(str(live))
    notes = layer.customLayerData.get("flux", {}) if layer else {}
    target = notes.get("target")
    return Path(os.path.normpath(live.parent / target)) if target else None


def _reload_moved_layers(resolver: Ar.Resolver) -> None:
    from pxr import Sdf  # noqa: PLC0415 - only a scene with USD loads it

    for layer in Sdf.Layer.GetLoadedLayers():
        path = _layer_path(layer) if layer else None
        if not path:
            continue
        opened = Path(str(resolver.Resolve(layer.identifier)))
        if _key(opened) != _key(Path(layer.realPath)):
            layer.UpdateAssetInfo()
            layer.Reload(force=True)


def _layer_path(layer: Sdf.Layer) -> Path | None:
    """The path that the scene reads, `live/`, whatever version it opens; None for a layer that is not a file."""
    from pxr import Sdf  # noqa: PLC0415 - only a scene with USD loads it

    path, _arguments = Sdf.Layer.SplitIdentifier(layer.identifier)
    if layer.anonymous or not layer.realPath or not os.path.isabs(path):
        return None
    return Path(os.path.normpath(path))


def _full(pins_file: Path, relative: str) -> Path:
    return Path(os.path.normpath(pins_file.parent / relative))


def _relative(file: Path, folder: Path) -> str:
    # ValueError on another drive: the resolver joins every path to the folder of the pins file.
    return Path(os.path.relpath(file, folder)).as_posix()


def _key(path: Path) -> str:
    return os.path.normcase(os.path.normpath(path))


def _warn(message: str) -> None:
    print(f"[FLUX] {message}")  # noqa: T201 - the console of Houdini is where the artist reads it
    if hou.isUIAvailable():
        hou.ui.setStatusMessage(f"FLUX : {message}", severity=hou.severityType.Warning)
