"""Export Maya scene / selection to disk.
Runs inside Maya (Python 3.10). Called via socket-dispatched commands or shelf.

Per-format export options arrive as a plain dict (keys defined in the frontend
schema app/src/lib/mayaExportOptions.ts) and are mapped here onto each format's
real command: cmds.file flags (ma/mb), FBXExport* MEL (fbx), an options string
(obj), AbcExport -j flags (abc) and mayaUSDExport kwargs (usd). Every option's
default is the one of the frontend schema, so an empty/None options dict exports the same.

What a format cannot hold is logged as a warning, and refused when the file would hold nothing.
"""

# pyright: reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import base64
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

# cmds.file() type identifiers per extension
_FILE_TYPES: dict[str, str] = {
    ".mb": "mayaBinary",
    ".ma": "mayaAscii",
    ".fbx": "FBX export",
    ".obj": "OBJexport",
}

# USD container extensions, all routed through mayaUSDExport.
_USD_EXTS: frozenset[str] = frozenset({".usd", ".usda", ".usdc"})

# mayaUSDExport flags the UI may pass. Keys == exact mayaUSDExport long flag names,
# so options flow straight through (see mayaExportOptions.ts USD schema).
_USD_BOOL_FLAGS: frozenset[str] = frozenset(
    {
        "exportUVs",
        "exportMaterials",
        "exportBlendShapes",
        "exportColorSets",
        "exportDisplayColor",
        "exportComponentTags",
        "exportVisibility",
        "exportInstances",
        "mergeTransformAndShape",
        "stripNamespaces",
        "eulerFilter",
        "staticSingleSample",
        "worldspace",
        "preserveUVSetNames",
        "normalizeNurbs",
        # Custom preset (2026-09-26): every other mayaUSDExport on|off flag.
        "exportAssignedMaterials",
        "exportMaterialCollections",
        "exportCollectionBasedBindings",
        "exportRefsAsInstanceable",
        "includeEmptyTransforms",
        "exportDistanceUnit",
        "writeDefaults",
    }
)

_USD_STR_FLAGS: frozenset[str] = frozenset(
    {
        "exportSkels",
        "exportSkin",
        "defaultMeshScheme",
        "geomSidedness",
        "upAxis",
        "kind",
        "shadingMode",
        "animationType",
        "materialsScopeName",
        "rootPrim",
        "rootPrimType",
        "defaultPrim",
        "renderLayerMode",
        "exportRelativeTextures",
    }
)

# Multi-use string flags: one value from the UI, passed as a list.
_USD_LIST_FLAGS: frozenset[str] = frozenset({"convertMaterialsTo"})

# Flags without value: set only when on.
_USD_SWITCH_FLAGS: frozenset[str] = frozenset({"renderableOnly", "defaultCameras"})

# Formats that carry an animation range inside ONE file (time samples, baked curves for FBX).
_ANIM_EXTS: frozenset[str] = frozenset({".abc", ".fbx", ".usd", ".usda", ".usdc"})

# The deformers an FBX file carries; "tweak" only holds the points moved by hand.
_FBX_DEFORMERS: frozenset[str] = frozenset({"skinCluster", "blendShape", "tweak"})


def export_selection(
    file_path: str | Path,
    extension: str,
    frame_start: int | None = None,
    frame_end: int | None = None,
    options: dict[str, Any] | None = None,
    frame_step: float | None = None,
) -> Path | None:
    """Export the current Maya selection to *file_path*.

    Supported extensions: .mb .ma .abc .fbx .obj .usd .usda .usdc
    frame_start/frame_end/frame_step apply to .abc, FBX and USD (one animated file);
    *options* is the per-format option dict (see module docstring). Returns the
    exported path, None on failure.
    """
    if not _IN_MAYA:
        log.error("export_selection: not running inside Maya")
        return None
    return _do_export(file_path, extension, True, frame_start, frame_end, options, frame_step)


def export_scene(
    file_path: str | Path,
    extension: str,
    frame_start: int | None = None,
    frame_end: int | None = None,
    options: dict[str, Any] | None = None,
    frame_step: float | None = None,
) -> Path | None:
    """Export the entire Maya scene to *file_path*.

    Supported extensions: .mb .ma .abc .fbx .obj .usd .usda .usdc
    frame_start/frame_end/frame_step apply to .abc, FBX and USD (one animated file);
    *options* is the per-format option dict (see module docstring). Returns the
    exported path, None on failure.
    """
    if not _IN_MAYA:
        log.error("export_scene: not running inside Maya")
        return None
    return _do_export(file_path, extension, False, frame_start, frame_end, options, frame_step)


def run_publish_export(
    file_path: str,
    extension: str,
    scope: str,
    result_path: str,
    frame_start: int | None = None,
    frame_end: int | None = None,
    options_b64: str = "",
    frame_step: float | None = None,
) -> None:
    """Export for the Flux publisher and persist a JSON result envelope.

    Runs inside Maya. Maya is a separate process from the Flux hub, so its log
    messages are otherwise invisible to the user. This captures every 'flux.*'
    log record emitted during the export and writes
    ``{ok, path, logs:[{level,msg}]}`` to *result_path*, letting the hub surface
    the real failure reason (e.g. a missing plugin) in the Flux console.

    *scope* is 'scene' for a full-scene export, anything else exports the selection.
    *options_b64* is base64(JSON) of the per-format option dict (empty = defaults).
    """

    records: list[dict[str, Any]] = []

    class _Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            try:
                msg = record.getMessage()
            except Exception:  # noqa: BLE001 - a Maya command can raise anything; reported to the caller
                msg = str(record.msg)
            records.append({"level": record.levelname, "msg": msg})

    collector = _Collector()
    collector.setLevel(logging.INFO)
    flux_root = logging.getLogger("flux")
    flux_root.addHandler(collector)

    # Decode per-format options (base64(JSON)). Never let a bad payload abort the export.
    options: dict[str, Any] | None = None
    if options_b64:
        try:
            options = json.loads(base64.b64decode(options_b64).decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the caller
            records.append({"level": "WARNING", "msg": f"could not decode export options: {exc!r}"})

    result: Path | None = None
    try:
        export_fn = export_scene if scope == "scene" else export_selection
        if extension in _ANIM_EXTS and frame_start is not None and frame_end is not None:
            result = export_fn(
                file_path,
                extension,
                frame_start=frame_start,
                frame_end=frame_end,
                options=options,
                frame_step=frame_step,
            )
        else:
            result = export_fn(file_path, extension, options=options)
    except Exception as exc:  # noqa: BLE001 - defensive, the export already guards
        records.append({"level": "ERROR", "msg": f"export raised: {exc!r}"})
    finally:
        flux_root.removeHandler(collector)

    envelope = {
        "ok": result is not None,
        "path": str(result) if result else None,
        "logs": records,
    }
    try:
        with open(result_path, "w", encoding="utf-8") as fh:
            json.dump(envelope, fh)
    except OSError as exc:
        log.error("run_publish_export: cannot write result envelope: %s", exc)


def _b(options: dict[str, Any] | None, key: str, default: bool) -> bool:
    if not options or key not in options:
        return default
    return bool(options[key])


def _s(options: dict[str, Any] | None, key: str, default: str) -> str:
    if not options or key not in options:
        return default
    return str(options[key])


def _i(options: dict[str, Any] | None, key: str, default: int) -> int:
    if not options or key not in options:
        return default
    try:
        return int(options[key])
    except (TypeError, ValueError):
        return default


def _ensure_plugin(plugin: str) -> bool:
    """Load *plugin* into Maya if not already loaded. Return True on success."""
    try:
        if not cmds.pluginInfo(plugin, q=True, loaded=True):
            cmds.loadPlugin(plugin, quiet=True)
        return True
    except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the caller
        log.error("Cannot load plugin %s: %s", plugin, exc)
        return False


def _normalise_ext(extension: str) -> str:
    return extension if extension.startswith(".") else f".{extension}"


def _maya_scene_kwargs(options: dict[str, Any] | None) -> dict[str, Any]:
    """cmds.file export flags for mayaAscii/mayaBinary. Defaults == Maya defaults."""
    return {
        "constructionHistory": _b(options, "construction_history", True),
        "channels": _b(options, "channels", True),
        "constraints": _b(options, "constraints", True),
        "expressions": _b(options, "expressions", True),
        "shader": _b(options, "shaders", True),
        "preserveReferences": _b(options, "preserve_references", False),
    }


def _lost_by_format(ext: str, selection_only: bool) -> bool:
    """Warn about what the artist sees and *ext* will not hold. False when the file would hold nothing."""
    if ext not in (".abc", ".fbx", ".obj"):
        return True
    exported: list[str] = cmds.ls(selection=True, long=True) if selection_only else cmds.ls(assemblies=True, long=True)
    if not exported:
        return True

    if ext == ".obj" and not cmds.ls(exported, dag=True, type=("mesh", "nurbsSurface")):
        log.error("Un OBJ ne garde que des surfaces, rien à écrire ici : choisis abc, usd ou fbx.")
        return False
    if ext != ".abc" and cmds.ls(exported, dag=True, type="particle"):
        log.warning("Un %s ne garde pas les particules : choisis abc ou usd, ou publie un cache.", ext)
    if cmds.ls(exported, dag=True, type="fluidShape"):
        log.warning("Un %s ne garde pas le volume d'un fluide, au mieux sa surface : publie un cache.", ext)

    surfaces = cmds.ls(exported, dag=True, type=("mesh", "nurbsSurface"), noIntermediate=True, long=True)
    if ext == ".fbx" and surfaces:
        lost = _deformers_lost_by_fbx(surfaces)
        if lost:
            names = ", ".join(lost)
            log.warning("Un FBX n'emporte pas ces déformeurs, le mesh sort figé : %s. Choisis abc.", names)
    return True


def _names_stay_distinct(ext: str, selection_only: bool, options: dict[str, Any] | None) -> bool:
    """False when removing the namespaces gives two objects the same name: Maya would stop or lose one of them."""
    option = "strip_namespaces" if ext == ".abc" else "stripNamespaces"
    if ext not in _USD_EXTS | {".abc"} or not _b(options, option, False):
        return True

    exported: list[str] = cmds.ls(selection=True, long=True) if selection_only else cmds.ls(assemblies=True, long=True)
    seen: dict[str, str] = {}
    for path in cmds.ls(exported, dag=True, long=True, noIntermediate=True) or []:
        name = "|".join(part.rsplit(":", 1)[-1] for part in path.split("|"))
        other = seen.setdefault(name, path)
        if other != path:
            log.error(
                "%s et %s auraient le même nom sans namespace : décoche « Strip namespaces » ou renomme l'un d'eux.",
                other,
                path,
            )
            return False
    return True


def _deformers_lost_by_fbx(surfaces: list[str]) -> list[str]:
    """The deformers of *surfaces* that an FBX file does not carry, each with its type."""
    lost: set[str] = set()
    for node in cmds.listHistory(surfaces, pruneDagObjects=True) or []:
        if "geometryFilter" not in cmds.nodeType(node, inherited=True):
            continue
        node_type = cmds.nodeType(node)
        if node_type not in _FBX_DEFORMERS:
            lost.add(f"{node} ({node_type})")
    return sorted(lost)


def _bake_step(frame_step: float | None) -> int:
    """The FBX bake only takes whole frames."""
    asked = float(frame_step or 1)
    step = max(1, int(asked))
    if step != asked:
        log.warning("Un FBX se calcule par images entières : pas de %g demandé, %d utilisé.", asked, step)
    return step


def _export_fbx(
    file_path: Path,
    selection_only: bool,
    options: dict[str, Any] | None,
    frame_start: int | None = None,
    frame_end: int | None = None,
    frame_step: float | None = None,
) -> bool:
    """Export FBX via the FBXExport* MEL API (deterministic, explicit settings).

    cmds.file(type="FBX export") uses whatever the plugin's persisted prefs are;
    driving FBXExport* directly makes every publish reproducible regardless of the
    artist's local FBX preferences. Each property set is guarded so one option
    unsupported by the running FBX plugin version never fails the whole export.
    """
    if not _ensure_plugin("fbxmaya"):
        log.error("FBX export: 'fbxmaya' plugin could not be loaded")
        return False

    import maya.mel as mel  # noqa: PLC0415 - only inside Maya

    o = options or {}
    path_fwd = str(file_path).replace("\\", "/")

    def _safe(expr: str) -> None:
        try:
            mel.eval(expr)
        except Exception as exc:  # noqa: BLE001 - unsupported flag on this FBX version, skip it
            log.warning("FBX option skipped (%s): %s", expr, exc)

    def _flag(cmd: str, val: bool) -> None:
        _safe(f"{cmd} -v {'true' if val else 'false'}")

    # Start from plugin defaults so nothing leaks from a previous export.
    _safe("FBXResetExport")

    # Geometry
    _flag("FBXExportSmoothingGroups", _b(o, "smoothing_groups", True))
    _flag("FBXExportSmoothMesh", _b(o, "smooth_mesh", True))
    _flag("FBXExportHardEdges", _b(o, "split_vertex_normals", False))
    _flag("FBXExportTangents", _b(o, "tangents", False))
    _flag("FBXExportTriangulate", _b(o, "triangulate", False))
    _flag("FBXExportInstances", _b(o, "instances", False))
    _flag("FBXExportReferencedAssetsContent", _b(o, "referenced_assets", False))

    # Deformers
    _flag("FBXExportSkins", _b(o, "skins", True))
    _flag("FBXExportShapes", _b(o, "blend_shapes", True))
    _flag("FBXExportSkeletonDefinitions", _b(o, "skeleton_definitions", False))

    # Animation / baking. A publish over a range bakes that range: a rig driven by constraints only moves baked.
    ranged = frame_start is not None and frame_end is not None
    bake = ranged or _b(o, "bake_animation", False)
    _flag("FBXExportBakeComplexAnimation", bake)
    if bake:
        start = frame_start if ranged else _i(o, "bake_start", 1)
        end = frame_end if ranged else _i(o, "bake_end", 100)
        step = _bake_step(frame_step) if ranged else _i(o, "bake_step", 1)
        _safe(f"FBXExportBakeComplexStart -v {start}")
        _safe(f"FBXExportBakeComplexEnd -v {end}")
        _safe(f"FBXExportBakeComplexStep -v {step}")
        log.info("FBX : animation écrite image par image de %s à %s, sans les clés d'origine.", start, end)
        _flag("FBXExportBakeResampleAnimation", _b(o, "resample_all", False))
    _flag("FBXExportApplyConstantKeyReducer", _b(o, "constant_key_reducer", False))
    _safe(f"FBXExportQuaternion -v {_s(o, 'quaternion', 'resample')}")

    # Scene content
    _flag("FBXExportConstraints", _b(o, "constraints", False))
    _flag("FBXExportCameras", _b(o, "cameras", True))
    _flag("FBXExportLights", _b(o, "lights", True))
    _flag("FBXExportEmbeddedTextures", _b(o, "embed_media", False))
    _flag("FBXExportInputConnections", _b(o, "input_connections", True))
    _flag("FBXExportIncludeChildren", _b(o, "include_children", True))
    _flag("FBXExportUseSceneName", _b(o, "use_scene_name", False))

    # More scene content / animation options
    _flag("FBXExportAnimationOnly", _b(o, "animation_only", False))
    _flag("FBXExportAudio", _b(o, "audio", False))
    _flag("FBXExportCacheFile", _b(o, "cache_file", False))
    _flag("FBXExportShapeAttributes", _b(o, "shape_attributes", False))
    _flag("FBXExportGenerateLog", _b(o, "generate_log", False))

    # File format
    _flag("FBXExportInAscii", _b(o, "ascii", False))
    _safe(f"FBXExportUpAxis {_s(o, 'up_axis', 'y')}")
    _safe(f"FBXExportFileVersion -v {_s(o, 'file_version', 'FBX202000')}")

    # The actual export must not be swallowed — let it raise to the outer guard.
    try:
        if selection_only:
            mel.eval(f'FBXExport -f "{path_fwd}" -s')
        else:
            mel.eval(f'FBXExport -f "{path_fwd}"')
        log.info("Exported (FBX) → %s", file_path.name)
        return True
    except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the caller
        log.error("FBX export failed: %s", exc)
        return False


def _obj_options_str(options: dict[str, Any] | None) -> str:
    """Build the OBJexport options string (groups/ptgroups/materials/smoothing/normals)."""

    def bit(key: str, default: bool) -> str:
        return "1" if _b(options, key, default) else "0"

    return (
        f"groups={bit('groups', True)};"
        f"ptgroups={bit('point_groups', False)};"
        f"materials={bit('materials', True)};"
        f"smoothing={bit('smoothing', True)};"
        f"normals={bit('normals', True)}"
    )


def _holds_mesh_or_camera(assembly: str) -> bool:
    """True when *assembly* is worth exporting. The cameras Maya makes itself (persp, top...) do not count."""
    if cmds.ls(assembly, dag=True, type="mesh", noIntermediate=True):
        return True
    cameras: list[str] = cmds.ls(assembly, dag=True, type="camera", long=True) or []
    return any(not cmds.camera(camera, query=True, startupCamera=True) for camera in cameras)


def _export_abc(
    file_path: Path,
    selection_only: bool,
    frame_start: int | None = None,
    frame_end: int | None = None,
    options: dict[str, Any] | None = None,
    frame_step: float | None = None,
) -> bool:
    """Export to Alembic matching 'Cache > Alembic Cache > Export {All|Selection} to Alembic'.

    Explicit -root flags are required — AbcExport silently writes an empty file when
    no roots are given on several Maya versions (confirmed via SO/44573304).
    cmds.AbcExport(j=...) is used (Python binding) to avoid nested MEL string quoting.
    """
    if not _ensure_plugin("AbcExport"):
        return False

    path_fwd = str(file_path).replace("\\", "/")

    # AbcExport -root must receive transform/group nodes, never shape nodes.
    # Shapes don't carry transformation data; using them as roots drops hierarchy
    # and produces empty or broken ABC files on many Maya versions.
    if selection_only:
        sel: list[str] = cmds.ls(sl=True, long=True) or []
        roots: list[str] = []
        for node in sel:
            if cmds.nodeType(node) == "transform":
                roots.append(node)
            else:
                # Shape or non-transform selected — use its parent transform
                parents: list[str] = cmds.listRelatives(node, parent=True, fullPath=True) or []
                roots.extend(parents)
        roots = list(dict.fromkeys(roots))  # deduplicate, preserve order
    else:
        # World-level assemblies that hold a mesh or a camera of the artist (equivalent to "Export All")
        all_assemblies: list[str] = cmds.ls(assemblies=True, long=True) or []
        roots = [a for a in all_assemblies if _holds_mesh_or_camera(a)]
        if not roots:
            # Fallback for non-standard scenes: direct parents of all mesh shapes
            all_shapes: list[str] = cmds.ls(type="mesh", long=True, noIntermediate=True) or []
            parents_set: set[str] = set()
            for s in all_shapes:
                p: list[str] = cmds.listRelatives(s, parent=True, fullPath=True) or []
                parents_set.update(p)
            roots = list(parents_set)

    if not roots:
        log.warning("ABC export: no DAG roots found (selection_only=%s)", selection_only)
        return False

    log.debug("ABC export roots (%d): %s", len(roots), roots)

    o = options or {}
    job_parts: list[str] = []
    if frame_start is not None and frame_end is not None:
        job_parts.append(f"-frameRange {frame_start} {frame_end}")
        if frame_step and float(frame_step) != 1.0:
            job_parts.append(f"-step {float(frame_step)}")
    if _b(o, "uv_write", True):
        job_parts.append("-uvWrite")
    if _b(o, "world_space", True):
        job_parts.append("-worldSpace")
    if _b(o, "write_visibility", True):
        job_parts.append("-writeVisibility")
    if _b(o, "renderable_only", False):
        job_parts.append("-renderableOnly")
    if _b(o, "strip_namespaces", False):
        job_parts.append("-stripNamespaces")
    if _b(o, "write_color_sets", False):
        job_parts.append("-writeColorSets")
    if _b(o, "write_uv_sets", False):
        job_parts.append("-writeUVSets")
    if _b(o, "write_face_sets", False):
        job_parts.append("-writeFaceSets")
    if _b(o, "euler_filter", False):
        job_parts.append("-eulerFilter")
    if _b(o, "no_normals", False):
        job_parts.append("-noNormals")
    if _b(o, "write_creases", False):
        job_parts.append("-writeCreases")
    if _b(o, "auto_subd", False):
        job_parts.append("-autoSubd")
    job_parts.append(f"-dataFormat {_s(o, 'data_format', 'ogawa')}")
    for root in roots:
        job_parts.append(f"-root {root}")
    job_parts.append(f'-file "{path_fwd}"')

    try:
        cmds.AbcExport(j=" ".join(job_parts))
        log.info("Exported (ABC) %d roots → %s", len(roots), file_path.name)
        return True
    except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the caller
        log.error("ABC export failed: %s", exc)
        return False


def _load_usd_plugin() -> bool:
    """Load the Maya USD plugin.

    The `mayaUSDExport` command is provided by `mayaUsdPlugin` (Maya 2022+).
    `mayaUsdExport` is kept as a fallback for older/renamed builds.
    """
    return any(_ensure_plugin(plugin) for plugin in ("mayaUsdPlugin", "mayaUsdExport"))


def _export_usd(
    file_path: Path,
    selection_only: bool,
    options: dict[str, Any] | None = None,
    frame_start: int | None = None,
    frame_end: int | None = None,
    frame_step: float | None = None,
) -> bool:
    if not _load_usd_plugin():
        log.error("USD export: Maya USD plugin unavailable (tried mayaUsdPlugin)")
        return False
    path_fwd = str(file_path).replace("\\", "/")
    # .usda -> ascii text, .usdc / .usd -> binary crate (standard, compact).
    usd_format = "usda" if file_path.suffix.lower() == ".usda" else "usdc"
    o = options or {}
    kwargs: dict[str, Any] = {"file": path_fwd, "defaultUSDFormat": usd_format}
    if selection_only:
        kwargs["selection"] = True
    # Animated export: time samples over the range into this single file.
    if frame_start is not None and frame_end is not None:
        kwargs["frameRange"] = (float(frame_start), float(frame_end))
        if frame_step and float(frame_step) != 1.0:
            kwargs["frameStride"] = float(frame_step)

    # Pass known flags straight through (keys are the real mayaUSDExport flag names).
    for key, val in o.items():
        if key in _USD_BOOL_FLAGS:
            kwargs[key] = 1 if bool(val) else 0
        elif key in _USD_STR_FLAGS:
            sval = str(val).strip()
            if sval:
                kwargs[key] = sval
        elif key in _USD_LIST_FLAGS:
            sval = str(val).strip()
            if sval and sval != "none":
                kwargs[key] = [sval]
        elif key in _USD_SWITCH_FLAGS and bool(val):
            kwargs[key] = True

    # Preserve Flux defaults when the UI did not provide them.
    kwargs.setdefault("exportUVs", 1)
    kwargs.setdefault("exportSkels", "none")
    kwargs.setdefault("defaultMeshScheme", "none")

    # An older mayaUsd refuses a flag it does not know ("Invalid flag 'x'"): drop that
    # flag and try again rather than failing the whole export.

    for _ in range(8):
        try:
            cmds.mayaUSDExport(**kwargs)
            return True
        except TypeError as exc:
            m = re.search(r"[Ii]nvalid flag '?(\w+)'?", str(exc))
            flag = m.group(1) if m else None
            if not flag or flag not in kwargs or flag in ("file", "selection"):
                log.error("USD export failed: %s", exc)
                return False
            log.warning("USD export: option %s inconnue de ce mayaUsd, ignoree", flag)
            kwargs.pop(flag)
        except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the caller
            log.error("USD export failed: %s", exc)
            return False
    log.error("USD export failed: too many unknown options")
    return False


def _do_export(
    file_path: str | Path,
    extension: str,
    selection_only: bool,
    frame_start: int | None,
    frame_end: int | None,
    options: dict[str, Any] | None,
    frame_step: float | None = None,
) -> Path | None:
    ext = _normalise_ext(extension).lower()
    out = Path(file_path).with_suffix(ext)
    out.parent.mkdir(parents=True, exist_ok=True)

    try:
        if not _lost_by_format(ext, selection_only) or not _names_stay_distinct(ext, selection_only, options):
            return None

        if ext == ".abc":
            return out if _export_abc(out, selection_only, frame_start, frame_end, options, frame_step) else None

        if ext in _USD_EXTS:
            return out if _export_usd(out, selection_only, options, frame_start, frame_end, frame_step) else None

        if ext == ".fbx":
            written = _export_fbx(out, selection_only, options, frame_start, frame_end, frame_step)
            return out if written else None

        if ext == ".obj":
            if not _ensure_plugin("objExport"):
                log.error("OBJ export: 'objExport' plugin could not be loaded")
                return None
            opts_str = _obj_options_str(options)
            if selection_only:
                cmds.file(str(out), force=True, type="OBJexport", options=opts_str, exportSelected=True)
            else:
                cmds.file(str(out), force=True, type="OBJexport", options=opts_str, exportAll=True)
            log.info("Exported (OBJ) → %s", out.name)
            return out

        # mayaAscii / mayaBinary
        file_type = _FILE_TYPES.get(ext)
        if file_type is None:
            log.error("Unsupported export extension: %s", ext)
            return None
        scene_kwargs = _maya_scene_kwargs(options)
        if selection_only:
            cmds.file(str(out), force=True, type=file_type, exportSelected=True, **scene_kwargs)
        else:
            cmds.file(str(out), force=True, type=file_type, exportAll=True, **scene_kwargs)
        log.info("Exported %s → %s", "selection" if selection_only else "scene", out.name)
        return out
    except Exception as exc:  # noqa: BLE001 - a Maya command can raise anything; reported to the caller
        log.error("export failed for %s: %s", out.name, exc)
        return None
