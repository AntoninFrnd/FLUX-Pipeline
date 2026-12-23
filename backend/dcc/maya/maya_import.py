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

_IN_MAYA = cmds is not None

_FILE_TYPES: dict[str, str] = {
    ".mb": "mayaBinary",
    ".ma": "mayaAscii",
    ".fbx": "FBX",
    ".obj": "OBJ",
}

# USD container extensions, imported via the mayaUsd "USD Import" translator.
_USD_EXTS: frozenset[str] = frozenset({".usd", ".usda", ".usdc", ".usdz"})


def import_file(file_path: str | Path) -> list[str] | None:
    """Import *file_path* into the current Maya scene.

    Supported extensions: .mb .ma .abc .fbx .obj
    Returns the list of created node names on success, None on failure.
    """
    if not _IN_MAYA:
        log.error("import_file: not running inside Maya")
        return None

    src = Path(file_path)
    ext = src.suffix.lower()

    try:
        if ext == ".abc":
            if not _ensure_plugin("AbcImport"):
                return None
            path_fwd = str(src).replace("\\", "/")
            # cmds.file with type="Alembic" uses the registered file translator,
            # the same path as File > Import in Maya. Both mel.eval('AbcImport ...')
            # and cmds.AbcImport() reported empty groups because they share the same
            # underlying MEL command; cmds.file goes through a different code path.
            nodes: list[str] = (
                cmds.file(
                    path_fwd,
                    i=True,
                    type="Alembic",
                    ignoreVersion=True,
                    returnNewNodes=True,
                )
                or []
            )
            log.info("Imported (ABC) %s → %d nodes", src.name, len(nodes))
            return nodes

        if ext in _USD_EXTS:
            if not _load_usd_plugin():
                log.error("USD import: Maya USD plugin unavailable (tried mayaUsdPlugin)")
                return None
            try:
                # Read the published look (UsdPreviewSurface -> standardSurface): the
                # plain translator imports every mesh on the default grey material.
                nodes = (
                    cmds.mayaUSDImport(
                        file=str(src),
                        shadingMode=[["useRegistry", "UsdPreviewSurface"]],
                        preferredMaterial="standardSurface",
                        readAnimData=True,
                    )
                    or []
                )
            except (TypeError, RuntimeError) as exc:
                log.warning("USD import with materials failed (%s), plain import", exc)
                nodes = (
                    cmds.file(
                        str(src),
                        i=True,
                        type="USD Import",
                        ignoreVersion=True,
                        returnNewNodes=True,
                    )
                    or []
                )
            log.info("Imported (USD) %s → %d nodes", src.name, len(nodes))
            return nodes

        if ext == ".fbx":
            _ensure_plugin("fbxmaya")

        file_type = _FILE_TYPES.get(ext)
        if file_type is None:
            log.error("Unsupported import extension: %s", ext)
            return None
        nodes = cmds.file(
            str(src),
            i=True,
            type=file_type,
            ignoreVersion=True,
            returnNewNodes=True,
        )
        nodes = nodes or []
        log.info("Imported %s → %d nodes", src.name, len(nodes))
        return nodes
    except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the hub
        log.error("import_file failed for %s: %s", src.name, exc)
        return None


def open_proxy(file_path: str | Path) -> list[str] | None:
    """Open a USD stage as a mayaUsdProxyShape (V4, 2026-09-18): nothing is flattened,
    variant sets stay switchable. *file_path* must be ASCII (the hub sends the Windows
    short path of an accented folder). Returns [transform, shape] or None."""
    src = Path(str(file_path))
    if not _load_usd_plugin():
        log.error("proxy USD: plugin mayaUsdPlugin indisponible")
        return None
    try:
        name = re.sub(r"[^A-Za-z0-9_]", "_", src.stem.removesuffix("_last")) or "usd"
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
        nodes = open_proxy(file_path) if mode == "proxy" else import_file(file_path)
        if nodes:
            _show_imported_range(nodes)
        if nodes is not None and tag_json:
            # Where the import comes from: the shelf button "MAJ" follows LAST (X4).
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


def reference_file(file_path: str | Path) -> str | None:
    """Create a Maya reference from *file_path*.

    Supported extensions: .mb .ma .abc .fbx .obj
    Returns the reference node name on success, None on failure.
    """
    if not _IN_MAYA:
        log.error("reference_file: not running inside Maya")
        return None

    src = Path(file_path)
    ext = src.suffix.lower()

    try:
        if ext == ".fbx":
            _ensure_plugin("fbxmaya")

        nodes = cmds.file(
            str(src),
            reference=True,
            ignoreVersion=True,
            returnNewNodes=True,
        )
        ref_node = nodes[0] if nodes else None
        log.info("Referenced %s → %s", src.name, ref_node)
        return ref_node
    except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the hub
        log.error("reference_file failed for %s: %s", src.name, exc)
        return None


def open_importer() -> None:
    """Launch the Flux Hub to use its importer. Called from Maya shelf button."""
    from dcc.maya.maya_connection import open_hub  # noqa: PLC0415 - only inside Maya

    open_hub()


def _load_usd_plugin() -> bool:
    """Load the Maya USD plugin (provides the 'USD Import' file translator)."""
    return any(_ensure_plugin(plugin) for plugin in ("mayaUsdPlugin", "mayaUsdImport"))


def _ensure_plugin(plugin: str) -> bool:
    try:
        if not cmds.pluginInfo(plugin, q=True, loaded=True):
            cmds.loadPlugin(plugin, quiet=True)
        return True
    except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the hub
        log.error("Cannot load plugin %s: %s", plugin, exc)
        return False
