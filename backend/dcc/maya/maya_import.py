"""Import / reference files into the current Maya scene.
Runs inside Maya (Python 3.10). Also exposes open_importer() for shelf button.
"""

# pyright: reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, cast

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path inside Maya
from flux_runtime.logs import get_logger

log = get_logger(__name__)

try:
    import maya.cmds as cmds
except ImportError:
    cmds = cast("Any", None)

_FILE_TYPES: dict[str, str] = {
    ".mb": "mayaBinary",
    ".ma": "mayaAscii",
    ".fbx": "FBX",
    ".obj": "OBJ",
    ".abc": "Alembic",
    ".usd": "USD Import",
    ".usda": "USD Import",
    ".usdc": "USD Import",
    ".usdz": "USD Import",
}
_PLUGINS: dict[str, str] = {"FBX": "fbxmaya", "Alembic": "AbcImport", "USD Import": "mayaUsdPlugin"}

# Without them Maya reads a USD file still, and every mesh on its grey material.
_READ_OPTIONS: dict[str, str] = {
    "USD Import": "readAnimData=1;shadingMode=[[useRegistry,UsdPreviewSurface]];preferredMaterial=standardSurface",
}


def import_file(file_path: str | Path) -> list[str] | None:
    """Import *file_path* into the current Maya scene. Returns the new nodes, None on failure."""
    return _read_file(Path(file_path), i=True)


def reference_file(file_path: str | Path) -> list[str] | None:
    """Reference *file_path* in the current scene, in a namespace named after the file.

    Returns the new nodes, None on failure. Maya numbers the namespace when the file is referenced again.
    """
    src = Path(file_path)
    namespace = re.sub(r"[^A-Za-z0-9_]", "_", src.stem)
    if namespace[0].isdigit():
        namespace = f"_{namespace}"
    return _read_file(src, reference=True, namespace=namespace)


def _read_file(src: Path, **how: bool | str) -> list[str] | None:
    """Maya's own file command, the same for every format: its Alembic and USD commands miss groups or whole shots."""
    file_type = _FILE_TYPES.get(src.suffix.lower())
    if file_type is None:
        log.error("Maya cannot read this format: %s", src.suffix)
        return None

    plugin = _PLUGINS.get(file_type)
    if plugin and not _ensure_plugin(plugin):
        return None

    options = _READ_OPTIONS.get(file_type)
    if options:
        how["options"] = options
    try:
        nodes: list[str] = cmds.file(src.as_posix(), type=file_type, ignoreVersion=True, returnNewNodes=True, **how)
    except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the hub
        log.error("Maya could not read %s: %s", src.name, exc)
        return None
    log.info("Read %s -> %d nodes", src.name, len(nodes or []))
    return nodes or []


def open_proxy(file_path: str | Path) -> list[str] | None:
    """Open a USD stage as a mayaUsdProxyShape (V4, 2026-09-18): nothing is flattened,
    variant sets stay switchable. *file_path* must be ASCII (the hub sends the Windows
    short path of an accented folder). Returns [transform, shape] or None."""
    src = Path(str(file_path))
    if not _ensure_plugin("mayaUsdPlugin"):
        log.error("proxy USD: plugin mayaUsdPlugin indisponible")
        return None
    try:
        name = re.sub(r"[^A-Za-z0-9_]", "_", src.stem.removesuffix("_live")) or "usd"
        tr = cmds.createNode("transform", name=f"{name}_usd")
        shape = cmds.createNode("mayaUsdProxyShape", parent=tr, name=f"{name}_usdShape")
        cmds.setAttr(f"{shape}.filePath", str(src).replace("\\", "/"), type="string")
        if cmds.objExists("time1"):
            cmds.connectAttr("time1.outTime", f"{shape}.time", force=True)
        log.info("proxy USD: %s -> %s", src.name, shape)
        return [tr, shape]
    except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the hub
        log.error("proxy USD failed for %s: %s", src.name, exc)
        return None


def run_import(file_path: str | Path, result_path: str, mode: str = "import", tag_json: str = "") -> None:
    """Import for the Flux hub and persist a JSON result envelope.

    Runs inside Maya. Maya is a separate process from the hub, so its log messages
    are otherwise invisible. This captures every 'flux.*' log record emitted during
    the import and writes ``{ok, nodes, logs:[{level,msg}]}`` to *result_path*, so
    the hub can tell whether the import actually succeeded and surface the reason.
    """

    records: list[dict[str, str]] = []

    class _Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            try:
                msg = record.getMessage()
            except Exception:  # noqa: BLE001 - a Maya command can raise anything; reported to the hub
                msg = str(record.msg)
            records.append({"level": record.levelname, "msg": msg})

    collector = _Collector()
    collector.setLevel(logging.INFO)
    flux_root = logging.getLogger("flux")
    flux_root.addHandler(collector)

    nodes: list[str] | None = None
    try:
        nodes = _LOADERS[mode](file_path)
        if nodes:
            _show_imported_range(nodes)
        if nodes is not None and tag_json and mode != "reference":
            # Where the import comes from: the shelf button "MAJ" follows LIVE (X4). It re-imports in place, which
            # Maya forbids on referenced nodes: a reference reads its file again by itself.
            from dcc.maya.maya_update import tag_nodes  # noqa: PLC0415 - only inside Maya

            tag_nodes(nodes, json.loads(tag_json))
    except Exception as exc:  # noqa: BLE001 - defensive, the import already guards
        records.append({"level": "ERROR", "msg": f"import raised: {exc!r}"})
    finally:
        flux_root.removeHandler(collector)

    try:
        with open(result_path, "w", encoding="utf-8") as fh:
            json.dump({"ok": nodes is not None, "nodes": nodes or [], "logs": records}, fh)
    except OSError as exc:
        log.error("run_import: cannot write result envelope: %s", exc)


def _show_imported_range(nodes: list[str]) -> None:
    """Open the time slider on the animation *nodes* brought, unless the slider already shows all of it."""
    times: list[float] = []
    for curve in cmds.ls(nodes, type="animCurve") or []:
        times.extend(cmds.keyframe(curve, query=True, timeChange=True) or [])
    for node in cmds.ls(nodes, type="AlembicNode") or []:
        times.extend([cmds.getAttr(f"{node}.startFrame"), cmds.getAttr(f"{node}.endFrame")])
    for node in cmds.ls(nodes, type="cacheFile") or []:
        times.extend([cmds.getAttr(f"{node}.sourceStart"), cmds.getAttr(f"{node}.sourceEnd")])

    if not times or min(times) == max(times):
        return
    start, end = min(times), max(times)
    shown_from: float = cmds.playbackOptions(query=True, minTime=True)
    shown_to: float = cmds.playbackOptions(query=True, maxTime=True)
    if shown_from <= start and end <= shown_to:
        return
    # The outer range only grows: nothing the artist had becomes unreachable.
    cmds.playbackOptions(
        edit=True,
        animationStartTime=min(start, cmds.playbackOptions(query=True, animationStartTime=True)),
        animationEndTime=max(end, cmds.playbackOptions(query=True, animationEndTime=True)),
        minTime=start,
        maxTime=end,
    )


_LOADERS = {"import": import_file, "proxy": open_proxy, "reference": reference_file}


def open_importer() -> None:
    """Launch the Flux Hub to use its importer. Called from Maya shelf button."""
    from dcc.maya.maya_connection import open_hub  # noqa: PLC0415 - only inside Maya

    open_hub()


def _ensure_plugin(plugin: str) -> bool:
    try:
        if not cmds.pluginInfo(plugin, q=True, loaded=True):
            cmds.loadPlugin(plugin, quiet=True)
        return True
    except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the hub
        log.error("Cannot load plugin %s: %s", plugin, exc)
        return False
