"""
FLUX — Houdini export helpers.
Builds hou.* code strings and dispatches them to a running Houdini instance
via HoudiniClient.run().  No hou import required on this side.

Two usage modes:
  1. Programmatic export  — export_geo() / export_scene()
     Creates a temp ROP or uses geometry.saveToFile(). Useful for quick exports.

  2. ROP publish workflow — publish_houdini_rop()
     Builds a versioned pipeline path from tokens, sets it on the user's selected
     ROP node, triggers the cook, and archives the previous version.
     Reuses publish_core / version_resolver — no duplication.

Supported formats:
    Geometry  : .bgeo  .bgeo.sc  .geo  .obj  .abc
    Scene     : .hip  .hiplc  .hipnc
"""

# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import shutil
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path
from core.constants import DEFAULT_PADDING
from core.paths import ensure_dir
from flux_runtime.logs import get_logger

from dcc.houdini.client import HoudiniClient, houdini_client
from dcc.houdini.project_root import PROJECT_ROOT_CODE

# Every function takes ``client=`` (a HoudiniClient, or any object with run / state): the
# Flows session of a chosen instance (P6a, 02 §8). None = the singleton, which follows the
# instance chosen in FLUX (behaviour of every existing caller).


def _with(client: HoudiniClient | None) -> dict[str, Any]:
    """``client=`` only when one is given: the internal calls stay as they were without it."""
    return {"client": client} if client is not None else {}


log = get_logger(__name__)

_GEO_NATIVE_EXTS: frozenset[str] = frozenset({".bgeo", ".bgeo.sc", ".geo", ".obj"})
_SCENE_EXTS: frozenset[str] = frozenset({".hip", ".hiplc", ".hipnc"})

# Houdini ROP node type → output path parameter name
_ROP_PARM: dict[str, str] = {
    "rop_geometry": "sopoutput",
    "alembic": "filename",
    "rop_alembic": "filename",
    "usdexport": "lopoutput",
    "usd_rop": "lopoutput",  # USD ROP LOP (Solaris)
    "usd": "lopoutput",  # USD ROP (/out)
    "rop_fbx": "sopoutput",
    "filmboxfbx": "sopoutput",  # Filmbox FBX ROP (/out)
    "ifd": "vm_picture",  # Mantra
    "karma": "picture",
    "karma_old": "picture",
    "opengl": "picture",
    "rop_comp": "copoutput",
    "rop_image": "copoutput",  # Copernicus
    "filmboxcharacterimport": "fileName",
}
# Tried in order when node type is not in _ROP_PARM
_FALLBACK_PARMS = ("sopoutput", "filename", "picture", "vm_picture", "lopoutput", "fileName")

FRAME_PADDING = 4  # $F4 → 0001, 0002 …

_BACKEND = Path(__file__).resolve().parents[2]
_NODE_EXPORT = "dcc.houdini.houdini_node_export"


def _norm_ext(extension: str) -> str:
    return extension if extension.startswith(".") else f".{extension}"


# ── Programmatic export ────────────────────────────────────────────────────────


def export_geo(
    node_path: str, file_path: str | Path, extension: str, *, client: HoudiniClient | None = None
) -> dict[str, Any]:
    """Export geometry from a Houdini SOP node to disk.

    Supported extensions: .bgeo  .bgeo.sc  .geo  .obj  .abc
    Returns {"ok": True, "path": "..."} or {"ok": False, "error": "..."}.
    """
    ext = _norm_ext(extension).lower()
    out = str(Path(file_path).with_suffix(ext)).replace("\\", "/")

    if ext in _GEO_NATIVE_EXTS:
        code = textwrap.dedent(f"""\
            import pathlib
            _out = {out!r}
            pathlib.Path(_out).parent.mkdir(parents=True, exist_ok=True)
            _node = hou.node({node_path!r})
            if _node is None:
                raise RuntimeError("Node not found: {node_path}")
            _geo = _node.geometry()
            if _geo is None:
                raise RuntimeError("No geometry on node: {node_path}")
            _geo.saveToFile(_out)
            result = {{"ok": True, "path": _out}}
        """)

    elif ext == ".abc":
        # Temporary Alembic ROP — created in /out, cooked, destroyed.
        code = textwrap.dedent(f"""\
            import pathlib
            _out = {out!r}
            pathlib.Path(_out).parent.mkdir(parents=True, exist_ok=True)
            _node = hou.node({node_path!r})
            if _node is None:
                raise RuntimeError("Node not found: {node_path}")
            _obj = _node if _node.childTypeCategory() == hou.objNodeTypeCategory() else _node.parent()
            _rop = hou.node("/out").createNode("alembic")
            try:
                _rop.parm("filename").set(_out)
                _rop.parm("root").set(_obj.path())
                _rop.parm("objects").set(_obj.path())
                _rop.render()
                result = {{"ok": True, "path": _out}}
            finally:
                _rop.destroy()
        """)

    else:
        return {"ok": False, "error": f"Unsupported geometry extension: {ext}"}

    resp = (client or houdini_client).run(code)
    if resp.get("ok"):
        log.info("Houdini geo export → %s", out)
    else:
        log.error("Houdini geo export failed: %s", resp.get("error"))
    return resp


def export_scene(
    file_path: str | Path, extension: str = ".hip", *, client: HoudiniClient | None = None
) -> dict[str, Any]:
    """Save the current Houdini scene to disk.

    Supported extensions: .hip  .hiplc  .hipnc
    Returns {"ok": True, "path": "..."} or {"ok": False, "error": "..."}.
    """
    ext = _norm_ext(extension).lower()
    if ext not in _SCENE_EXTS:
        return {"ok": False, "error": f"Unsupported scene extension: {ext}"}

    out = str(Path(file_path).with_suffix(ext)).replace("\\", "/")
    code = textwrap.dedent(f"""\
        import pathlib
        _out = {out!r}
        pathlib.Path(_out).parent.mkdir(parents=True, exist_ok=True)
        hou.hipFile.save(_out)
        result = {{"ok": True, "path": _out}}
    """)

    resp = (client or houdini_client).run(code)
    if resp.get("ok"):
        log.info("Houdini scene saved → %s", out)
    else:
        log.error("Houdini scene save failed: %s", resp.get("error"))
    return resp


# ── ROP publish workflow ───────────────────────────────────────────────────────


def build_rop_output_path(
    project_path: Path | str,
    filename: str,
    extension: str,
    is_sequence: bool = False,
    frame_padding: int = FRAME_PADDING,
) -> tuple[Path, int] | tuple[None, None]:
    """Build the versioned output path to set on a Houdini ROP.

    Reuses resolve_publish_path (tokens) + reserve_version (publish_layout).
    The ROP writes the immutable version; LIVE is derived after the cook.

    Single file : dest_folder/vNNN/basename_vNNN.ext
    Sequence    : dest_folder/vNNN/basename_vNNN.$F4.ext

    Returns (output_path, version) or (None, None) on failure.
    """
    from core.publish_store.publish_layout import (  # noqa: PLC0415 - loaded when used
        flat_version_path,
        reserve_version,
        sequence_folder,
    )
    from core.publish_store.resolve import resolve_publish_path  # noqa: PLC0415 - loaded when used
    from flux_naming.naming import get_base_name  # noqa: PLC0415 - loaded when used

    project_path = Path(project_path)
    ext = _norm_ext(extension)
    full_name = f"{filename}{ext}"

    dest_folder = resolve_publish_path(project_path, full_name)
    if dest_folder is None:
        log.error("Cannot resolve publish path for: %s", full_name)
        return None, None

    ensure_dir(dest_folder)
    base_name = get_base_name(full_name)
    ver = reserve_version(dest_folder, base_name, ext)

    if is_sequence:
        seq_folder = sequence_folder(dest_folder, base_name, ver)
        ensure_dir(seq_folder)
        frame_token = f"$F{frame_padding}"
        output_path = seq_folder / f"{base_name}_{seq_folder.name}.{frame_token}{ext}"
    else:
        output_path = flat_version_path(dest_folder, base_name, ver, ext)

    return output_path, ver


def set_rop_output(
    rop_node_path: str, output_path: str | Path, *, client: HoudiniClient | None = None
) -> dict[str, Any]:
    """Set the output path parameter on an existing Houdini ROP node.

    Auto-detects the correct parameter name from the node type.
    Falls back to trying common parameter names if type is unknown.
    Returns {"ok": True, "parm": "...", "path": "..."} or {"ok": False, "error": "..."}.
    """
    out = str(output_path).replace("\\", "/")
    parm_map_repr = repr(_ROP_PARM)
    fallback_repr = repr(_FALLBACK_PARMS)

    code = textwrap.dedent(f"""\
        _node = hou.node({rop_node_path!r})
        if _node is None:
            raise RuntimeError("ROP node not found: {rop_node_path}")
        _type = _node.type().name()
        _parm_map = {parm_map_repr}
        _fallback = {fallback_repr}
        _parm_name = _parm_map.get(_type)
        if _parm_name is None:
            for _p in _fallback:
                if _node.parm(_p) is not None:
                    _parm_name = _p
                    break
        if _parm_name is None:
            raise RuntimeError(f"Cannot detect output parm on ROP type: {{_type}}")
        _node.parm(_parm_name).set({out!r})
        result = {{"ok": True, "parm": _parm_name, "node_type": _type, "path": {out!r}}}
    """)

    resp = (client or houdini_client).run(code)
    if resp.get("ok"):
        parm = (resp.get("result") or {}).get("parm")
        log.info("Set ROP output parm '%s' -> %s", parm, out)
    else:
        log.error("set_rop_output failed: %s", resp.get("error"))
    return resp


def cook_rop(
    rop_node_path: str,
    frame_range: tuple[int, int, int] | None = None,
    *,
    client: HoudiniClient | None = None,
) -> dict[str, Any]:
    """Trigger a Houdini ROP cook.

    frame_range: (start, end, step) — uses ROP's own frame range when None.
    Returns {"ok": True} or {"ok": False, "error": "..."}.
    """
    if frame_range is not None:
        fr_repr = repr(frame_range)
        code = textwrap.dedent(f"""\
            _node = hou.node({rop_node_path!r})
            if _node is None:
                raise RuntimeError("ROP node not found: {rop_node_path}")
            _node.render(frame_range={fr_repr})
            result = {{"ok": True}}
        """)
    else:
        code = textwrap.dedent(f"""\
            _node = hou.node({rop_node_path!r})
            if _node is None:
                raise RuntimeError("ROP node not found: {rop_node_path}")
            _node.render()
            result = {{"ok": True}}
        """)

    resp = (client or houdini_client).run(code)
    if resp.get("ok"):
        log.info("ROP cook complete: %s", rop_node_path)
    else:
        log.error("cook_rop failed: %s", resp.get("error"))
    return resp


def export_via_node(
    node_path: str,
    extension: str,
    output_path: str | Path,
    frame_range: tuple[int, int, int] | None = None,
    options: dict[str, Any] | None = None,
    attr_filter: dict[str, Any] | None = None,
    *,
    client: HoudiniClient | None = None,
) -> dict[str, Any]:
    """Export from ANY selected node, through `houdini_node_export.export_node` run inside Houdini.

    With *frame_range* abc and USD write ONE animated file (time samples). *options* is a {parm_name: value} dict of
    ROP parameters (see houdiniExportOptions.ts), *attr_filter* filters the point attributes of a SOP.
    Returns {"ok": True, "result": {"rop": ..., "warnings": [...]}} or {"ok": False, "error": "..."}.
    """
    out = str(output_path).replace("\\", "/")
    frames = tuple(frame_range) if frame_range else None
    arguments = (node_path, _norm_ext(extension).lower(), out, _ROP_PARM, frames, options, attr_filter)

    # Imported again each time: an open Houdini would keep the code of the FLUX it started with.
    code = textwrap.dedent(f"""\
        import sys
        sys.path.insert(0, {str(_BACKEND)!r})
        sys.modules.pop({_NODE_EXPORT!r}, None)
        from {_NODE_EXPORT} import export_node
        result = export_node(*{arguments!r})
    """)

    resp = (client or houdini_client).run(code)
    if resp.get("ok"):
        log.info("Houdini export via node %s -> %s", node_path, out)
        for warning in (resp.get("result") or {}).get("warnings", []):
            log.warning("[Houdini] %s", warning)
    else:
        log.error("export_via_node failed: %s", resp.get("error"))
    return resp


def publish_houdini_rop(
    project_path: Path | str,
    filename: str,
    extension: str,
    rop_node_path: str | None = None,
    is_sequence: bool = False,
    frame_range: tuple[int, int, int] | None = None,
    frame_padding: int = FRAME_PADDING,
    description: str = "",
    user: str = "",
    options: dict[str, Any] | None = None,
    attr_filter: dict[str, Any] | None = None,
    *,
    client: HoudiniClient | None = None,
) -> dict[str, Any]:
    """Publish what a node holds, or the scene itself for a .hip extension.

    The version is reserved, Houdini writes straight into it, LIVE is derived and the publish is logged. A failed
    export removes its partial output. *rop_node_path* defaults to the first selected node.

    Returns {"ok": True, "path": "...", "version": N} or {"ok": False, "error": "..."}, with "warnings" when the
    file does not hold everything.
    """
    ext = _norm_ext(extension)
    is_scene = ext in _SCENE_EXTS
    # A scene is saved whole: never wait on a node selection for it.
    if not is_scene and rop_node_path is None:
        selected = (client or houdini_client).state().get("selected_nodes", [])
        if not selected:
            return {"ok": False, "error": "Sélectionne dans Houdini le node à publier"}
        rop_node_path = selected[0]
    is_sequence = is_sequence and not is_scene

    output_path, version = build_rop_output_path(project_path, filename, extension, is_sequence, frame_padding)
    if output_path is None or version is None:
        return {"ok": False, "error": f"Cannot resolve pipeline path for: {filename}{ext}"}
    target = _Version(Path(project_path), output_path, f"{filename}{ext}", ext, version, is_sequence)

    if is_scene:
        exported = export_scene(output_path, ext, **_with(client))
    else:
        # A node path: the selection was read above when none was given.
        node_path = str(rop_node_path)
        exported = export_via_node(node_path, ext, output_path, frame_range, options, attr_filter, **_with(client))
    if not exported.get("ok"):
        target.discard()
        return {"ok": False, "error": "export: " + exported.get("error", "unknown")}
    problem = target.rendered_problem()
    if problem:
        return {"ok": False, "error": problem}

    active = target.finalize(user)
    written = exported.get("result") or {}
    if written.get("rop"):
        _store_portable_path(written["rop"], output_path, client)
    version_str = target.log(description, user)
    problem = target.last_problem()
    if problem:
        return {"ok": False, "error": problem}

    log.info("Houdini publish complete → %s (%s)", output_path.name, version_str)
    result: dict[str, Any] = {
        "ok": True,
        "path": str(output_path if is_sequence else active),
        "version": version,
        "version_str": version_str,
        "rop_node": f"scène {ext}" if is_scene else rop_node_path,
        "is_sequence": is_sequence,
    }
    if written.get("warnings"):
        result["warnings"] = written["warnings"]
    return result


@dataclass(frozen=True)
class _Version:
    """The version reserved for one publish, and what is done with it once Houdini wrote it."""

    project_path: Path
    output_path: Path
    full_name: str
    ext: str
    number: int
    is_sequence: bool

    @property
    def base_name(self) -> str:
        from flux_naming.naming import get_base_name  # noqa: PLC0415 - loaded when used

        return get_base_name(self.full_name)

    @property
    def folder(self) -> Path:
        return self.output_path.parent.parent  # <dest>/vNNN/<file or frames>

    def discard(self) -> None:
        from core.publish_store.publish_layout import discard_rendered_version  # noqa: PLC0415 - loaded when used

        discard_rendered_version(self.folder, self.base_name, self.ext, self.number, is_sequence=self.is_sequence)

    def rendered_problem(self) -> str | None:
        from core.publish_store.publish_layout import rendered_problem  # noqa: PLC0415 - loaded when used

        return rendered_problem(self.folder, self.base_name, self.ext, self.number, is_sequence=self.is_sequence)

    def last_problem(self) -> str | None:
        from core.publish_store.publish_layout import last_problem  # noqa: PLC0415 - loaded when used

        return last_problem(self.folder, self.base_name, self.ext, self.number)

    def finalize(self, user: str) -> Path:
        """Derive LIVE from the written version (.link for sequences), with the files that go beside it."""
        from features.publisher.api import finalize_publish  # noqa: PLC0415 - loaded when used

        live = finalize_publish(
            self.folder,
            self.base_name,
            self.ext,
            self.number,
            is_sequence=self.is_sequence,
            pattern=self.output_path.name if self.is_sequence else None,
            user=user,
        )
        if live is None:
            return self.output_path
        # An FBX names its vertex cache relative to itself: a copied LIVE needs the folder beside it too.
        cache = self.output_path.with_suffix(".fpc")
        if self.ext == ".fbx" and cache.is_dir() and live.parent != cache.parent:
            shutil.copytree(cache, live.parent / cache.name, dirs_exist_ok=True)
        return live

    def log(self, description: str, user: str) -> str:
        """Write the publish history, best effort. Returns the version as text."""
        from core.publish_store.modif_log import append_log  # noqa: PLC0415 - loaded when used
        from features.activity.api import log_publish  # noqa: PLC0415 - loaded when used
        from flux_naming.naming import format_version  # noqa: PLC0415 - loaded when used

        version_str = format_version(self.number, DEFAULT_PADDING)
        try:
            # The versioned name, not the live alias, so the history shows each version.
            log_publish(
                user or "unknown",
                f"{self.base_name}_{version_str}{self.ext}",
                self.project_path.name,
                dest_folder=self.output_path.parent,
                soft="houdini",
            )
            # The note log stays in the shared publish folder (spans all versions and formats).
            append_log(self.folder, self.base_name, version_str, description, user)
        except Exception as exc:  # noqa: BLE001 - the publish succeeded, its history is best effort
            log.warning("Logging failed (non-fatal): %s", exc)
        return version_str


def _store_portable_path(rop: str, output_path: Path, client: HoudiniClient | None) -> None:
    """Keep a "$JOB/..." path in the ROP of the artist, so the saved scene opens without FLUX. Opt-in."""
    from flux_actions.switch import portable_paths_enabled  # noqa: PLC0415 - loaded when used

    if not portable_paths_enabled():
        return
    # Only the folder goes through Houdini: expanding the file name would freeze the $F4 of a sequence.
    code = PROJECT_ROOT_CODE + f"result = flux_scene_path({output_path.parent.as_posix()!r})"
    folder = str((client or houdini_client).run(code).get("result") or "")
    if folder.startswith("$JOB"):  # only when the output sits in the project of the scene
        set_rop_output(rop, f"{folder}/{output_path.name}", **_with(client))
