"""
FLUX — Houdini import helpers.
Builds hou.* code strings and dispatches them to a running Houdini instance
via HoudiniClient.run().  No hou import required on this side.

Token path resolution stays in flux_naming.tokens + core.tokens_store — callers
are responsible for passing an already-resolved absolute file path. The node stores
it from $JOB, the project of the scene (project_root.py): the scene opens without FLUX.

Supported import extensions:
    .abc                    → Alembic SOP
    .usd / .usda / .usdc    → USD Import SOP
    .bgeo / .bgeo.sc / .geo / .obj / .ply / .stl / .vdb  → File SOP
    .fbx                    → KineFX FBX Character Import (SOP; carries boneCapture)

Skinned assets (Maya UsdSkel light export or FBX with skin) can be imported as a
KineFX character via create_character_import_node(): the imported mesh carries the
`boneCapture` point attribute (skin weights), joints matched by name 1:1.
"""

# hou and pxr ship no type stubs
# pyright: reportMissingImports=false, reportMissingModuleSource=false, reportMissingTypeStubs=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import re
import shutil
import textwrap
from pathlib import Path
from typing import Any

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path
from flux_runtime.logs import get_logger

from dcc.houdini.client import HoudiniClient, houdini_client
from dcc.houdini.object_import import import_as_objects
from dcc.houdini.project_root import PROJECT_ROOT_CODE


def _node_name_from(file_path: str | Path) -> str:
    """A Houdini-safe node name derived from the imported file's stem."""
    stem = Path(str(file_path)).name
    stem = stem.split(".")[0]  # drop all extensions (e.g. .bgeo.sc)
    safe = re.sub(r"[^A-Za-z0-9_]", "_", stem).strip("_")
    return safe or "import"


# Every function that talks to Houdini takes ``client=`` (the Flows session of a chosen
# instance, P6a); None = the singleton (behaviour of every existing caller).

log = get_logger(__name__)

# (node_type, path_parm_name)
_EXT_MAP: dict[str, tuple[str, str]] = {
    ".abc": ("alembic", "fileName"),
    ".usd": ("usdimport", "filepath1"),
    ".usda": ("usdimport", "filepath1"),
    ".usdc": ("usdimport", "filepath1"),
    ".usdz": ("usdimport", "filepath1"),
    ".bgeo": ("file", "file"),
    ".bgeo.sc": ("file", "file"),
    ".geo": ("file", "file"),
    ".obj": ("file", "file"),
    ".ply": ("file", "file"),
    ".stl": ("file", "file"),
    ".vdb": ("file", "file"),
    ".fbx": ("kinefx::fbxcharacterimport", ""),  # handled via create_character_import_node
}

# Common file-path parm names, tried when the mapped one is absent (version drift).
_FALLBACK_FILE_PARMS = ("filepath1", "filepath", "file", "fileName", "filename", "sopoutput")


# Appended to every import: a node is created even when its file cannot be read, only its cook tells.
_CHECK_CODE = """
_made = hou.node(result.get("node_path") or "")
if _made is not None:
    try:
        _made.cook(force=True)
    except hou.OperationFailed:
        pass
    if _made.errors():
        raise RuntimeError("%s : %s" % (_made.path(), " ".join(_made.errors())))
"""


def _run_import(code: str, file_path: str | Path, client: HoudiniClient | None) -> dict[str, Any]:
    """Run an import in Houdini; an answer is ok only when the node it made or changed cooks without error."""
    return (client or houdini_client).run(code + _store_code(file_path) + _CHECK_CODE)


def _store_code(file_path: str | Path) -> str:
    """Script that makes the node of ``result`` name *file_path* from $JOB, the project of the scene."""
    file_text = str(file_path).replace("\\", "/")
    if not file_text:
        return ""
    return f"""{PROJECT_ROOT_CODE}
_stored = hou.node(result.get("node_path") or "")
if _stored is not None:
    flux_store_file(_stored, {file_text!r})
"""


def _import_objects(file_path: str | Path, node_name: str, client: HoudiniClient | None) -> dict[str, Any] | None:
    """import_as_objects, with the file named from $JOB; None when a geometry node is enough."""
    answer = import_as_objects(file_path, node_name, client=client)
    if answer is None or not answer.get("ok"):
        return answer
    result = f"result = {answer['result']!r}\n"
    stored = (client or houdini_client).run(result + _store_code(file_path))
    return answer if stored.get("ok") else stored


def use_workspace(root: Path, *, client: HoudiniClient | None = None) -> dict[str, Any]:
    """Point ``$FLUX`` of the open Houdini session at *root*.

    Houdini reads it from its FLUX package at startup, so it still names the old workspace after a change in FLUX.
    """
    code = textwrap.dedent(f"""\
        import hou
        if hou.getenv("FLUX") != {root.as_posix()!r}:
            hou.putenv("FLUX", {root.as_posix()!r})
            hou.hscript("varchange FLUX")
        result = {{"flux": hou.getenv("FLUX")}}
    """)
    return (client or houdini_client).run(code)


def _get_ext(file_path: str | Path) -> str:
    s = str(file_path)
    if s.endswith(".bgeo.sc"):
        return ".bgeo.sc"
    return Path(s).suffix.lower()


def create_import_node(
    network_path: str, file_path: str | Path, *, client: HoudiniClient | None = None
) -> dict[str, Any]:
    """Create a Houdini import node in *network_path* for *file_path*.

    The node type is selected automatically from the file extension.
    *network_path* example: "/obj/geo1" for SOP context, "/obj" for FBX.

    Returns {"ok": True, "node_path": "...", "node_type": "..."} or {"ok": False, "error": "..."}.
    """
    ext = _get_ext(file_path)
    entry = _EXT_MAP.get(ext)
    if entry is None:
        return {"ok": False, "error": f"Unsupported import extension: {ext}"}
    node_name = f"flux_import_{_node_name_from(file_path)}"
    objects = _import_objects(file_path, node_name, client)
    if objects is not None:
        return objects
    if ext == ".fbx":
        # FBX is a KineFX character import (SOP) — routes through the dedicated path,
        # which also yields boneCapture. Fixes the old "not supported" gap.
        return create_character_import_node(network_path, file_path, client=client)

    node_type, parm_name = entry
    file_str = str(file_path).replace("\\", "/")
    candidates = repr([parm_name, *list(_FALLBACK_FILE_PARMS)])

    # Create the node, then set the file on the first parm that actually exists
    # (parm names drift across Houdini versions, e.g. usdimport -> filepath1).
    code = textwrap.dedent(f"""\
        _net = hou.node({network_path!r})
        if _net is None:
            raise RuntimeError("Network not found: {network_path}")
        _node = _net.createNode({node_type!r}, node_name={node_name!r})
        _set = False
        for _pn in {candidates}:
            if _pn and _node.parm(_pn) is not None:
                _node.parm(_pn).set({file_str!r}); _set = True; break
        _node.setSelected(True, clear_all_selected=True)
        result = {{"ok": True, "node_path": _node.path(), "node_type": {node_type!r}, "file_set": _set}}
    """)

    resp = _run_import(code, file_path, client)
    if resp.get("ok"):
        if (resp.get("result") or {}).get("file_set") is False:
            log.warning("create_import_node: no file parm found on %s for %s", node_type, Path(file_path).name)
        log.info("Created Houdini import node (%s) for %s", node_type, Path(file_path).name)
    else:
        log.error("create_import_node failed: %s", resp.get("error"))
    return resp


def create_character_import_node(
    network_path: str, file_path: str | Path, *, client: HoudiniClient | None = None
) -> dict[str, Any]:
    """Import a skinned asset as a KineFX character → mesh carries `boneCapture`.

    ``.usd/.usda/.usdc/.usdz`` → ``kinefx::usdcharacterimport``
    ``.fbx``                   → ``kinefx::fbxcharacterimport``

    These are SOP nodes, so if *network_path* is an OBJ context a Geometry node is
    created to hold the import. The file parameter is discovered at runtime (a file
    string parm, else the first parm whose name contains "file") so it works across
    Houdini versions. Joints map to the skeleton by name 1:1 (UsdSkel / FBX names).

    Returns {"ok", "node_path", "node_type", "file_set", "has_bonecapture",
    "point_count"} or {"ok": False, "error": "..."}.
    """
    ext = _get_ext(file_path)
    if ext in (".usd", ".usda", ".usdc", ".usdz"):
        node_type = "kinefx::usdcharacterimport"
    elif ext == ".fbx":
        node_type = "kinefx::fbxcharacterimport"
    else:
        return {"ok": False, "error": f"Character import needs .usd*/.fbx (got {ext})"}

    file_str = str(file_path).replace("\\", "/")
    code = textwrap.dedent(f"""\
        _net = hou.node({network_path!r})
        if _net is None:
            raise RuntimeError("Network not found: {network_path}")
        # KineFX character import is a SOP — wrap in a Geometry node if needed.
        if _net.childTypeCategory() == hou.objNodeTypeCategory():
            _net = _net.createNode("geo", node_name="flux_character")
        _node = _net.createNode({node_type!r}, node_name="flux_character_import")
        # KineFX divides an FBX by 100 by default: keep the numbers of the file, as abc and obj do.
        if _node.parm("convertunits") is not None:
            _node.parm("convertunits").set(0)

        # Find the file parm (version-agnostic): a file-reference string parm first,
        # else the first parm whose name mentions "file".
        _fp = None
        for _p in _node.parms():
            _t = _p.parmTemplate()
            try:
                if (_t.type() == hou.parmTemplateType.String
                        and _t.stringType() == hou.stringParmType.FileReference):
                    _fp = _p; break
            except Exception:
                pass
        if _fp is None:
            for _p in _node.parms():
                if "file" in _p.name().lower():
                    _fp = _p; break
        _set = False
        if _fp is not None:
            _fp.set({file_str!r}); _set = True

        _node.setSelected(True, clear_all_selected=True)

        # Cook and report whether boneCapture landed (so the hub can warn if not).
        _has_bc = False
        _npt = 0
        try:
            _g = _node.geometry()
            if _g is not None:
                _npt = _g.intrinsicValue("pointcount")
                _has_bc = _g.findPointAttrib("boneCapture") is not None
        except Exception:
            pass

        result = {{"ok": True, "node_path": _node.path(), "node_type": {node_type!r},
                   "file_set": _set, "has_bonecapture": _has_bc, "point_count": _npt}}
    """)

    resp = _run_import(code, file_path, client)
    if resp.get("ok"):
        r = resp.get("result") or {}
        if not r.get("file_set"):
            log.warning("create_character_import_node: no file parm found on %s", node_type)
        if not r.get("has_bonecapture"):
            log.warning(
                "create_character_import_node: %s imported but no boneCapture attr "
                "(check the asset carries skin weights)",
                Path(file_path).name,
            )
        log.info(
            "KineFX character import (%s) for %s -> boneCapture=%s, %s pts",
            node_type,
            Path(file_path).name,
            r.get("has_bonecapture"),
            r.get("point_count"),
        )
    else:
        log.error("create_character_import_node failed: %s", resp.get("error"))
    return resp


def _fallback_node_type(resolved_path: str) -> str:
    """Native Houdini node type to import *resolved_path* when the HDA is missing.

    Empty string when the extension has no native importer (caller then errors).
    """
    entry = _EXT_MAP.get(_get_ext(resolved_path))
    return entry[0] if entry else ""


def create_flux_importer_node(
    project: str = "",
    entity: dict[str, Any] | None = None,
    version: str = "live",
    resolved_path: str = "",
    *,
    client: HoudiniClient | None = None,
) -> dict[str, Any]:
    """Create a FLUX import node in the active Houdini network pane.

    Prefers the ``flux_importer`` HDA (token-driven, live re-resolve). When that
    node type is not registered in the running Houdini (HDA not built/installed, or
    a stale otls scan), and the backend already resolved a concrete file, it falls
    back to a NATIVE import node (usdimport / alembic / file / kinefx) for that file
    — so "Open in Houdini" works even without the HDA. *resolved_path* is the
    backend-resolved absolute file (see importer_resolve.resolve_import_path).

    *entity* holds the entity keys (type/name or [ep/]seq/shot + step/task/variant),
    set on the HDA as ``flux_<key>`` parms with ``flux_version`` (same parms as
    library_import.importer_source_for_file).

    Uses the current NetworkEditor pwd(); an OBJ context is wrapped in a Geometry
    node. Returns {"ok": True, "node_path": "...", "resolved_path": "...", "mode": "hda"|"native"}.
    """
    entity = entity or {}
    parms = {f"flux_{k}": str(v) for k, v in entity.items() if v}
    parms["flux_version"] = version or "live"
    node_label = entity.get("name") or entity.get("shot") or "import"
    fb_type = _fallback_node_type(resolved_path)
    fb_file = str(resolved_path).replace("\\", "/") if resolved_path else ""
    code = textwrap.dedent(f"""\
        import hou
        import re as _re
        try:
            _pane = hou.ui.paneTabOfType(hou.paneTabType.NetworkEditor)
            _pwd  = _pane.pwd() if _pane else hou.node("/obj")
        except Exception:
            _pwd = hou.node("/obj")
        if _pwd is None:
            _pwd = hou.node("/obj")
        # Node name derived from the import (asset/name), sanitised for Houdini.
        _nm = _re.sub(r"[^A-Za-z0-9_]", "_", ({node_label!r}).strip()) or "import"
        _cat = _pwd.childTypeCategory()
        # Import into the CURRENT context: /obj → new geo, SOP network → in place.
        # Any other context (e.g. /stage LOP) is incompatible with the SOP importer:
        # raise a clear error and create NO node rather than a node in the wrong place.
        if _cat == hou.objNodeTypeCategory():
            _target = _pwd.createNode("geo", node_name="flux_" + _nm)
        elif _cat == hou.sopNodeTypeCategory():
            _target = _pwd
        else:
            raise RuntimeError(
                "Contexte '" + _pwd.path() + "' incompatible avec l'importer FLUX (SOP). "
                "Place-toi dans /obj ou un réseau SOP (l'import USD /stage arrive bientôt)."
            )

        # Is the flux_importer HDA type actually registered here?
        _hda_type = hou.sopNodeTypeCategory().nodeType("flux_importer")
        _resolved = ""
        _mode = ""
        if _hda_type is not None:
            _node = _target.createNode("flux_importer", node_name="flux_import_" + _nm)
            if {project!r}:
                _node.parm("project").set({project!r})
            for _pn, _pv in {parms!r}.items():
                _node.parm(_pn).set(_pv)
            _node.setSelected(True, clear_all_selected=True)
            _mode = "hda"
            # Setting parms via .set() does NOT fire the HDA's resolve callback, and
            # OnCreated only prefetches menus — so resolved_path would stay empty and
            # nothing would import. Trigger the resolve explicitly now.
            # Use the NODE's own module (_node.hdaModule()), not hou.phm(): hou.phm()
            # returns the module of hou.pwd() (the current context, e.g. /obj), which
            # has no resolve_path → the call raised and was silently swallowed.
            try:
                _node.hdaModule().resolve_path(_node)
                _rp = _node.parm("resolved_path")
                _resolved = _rp.eval() if _rp is not None else ""
            except Exception as _re_exc:
                _sm = _node.parm("status_msg")
                if _sm is not None:
                    _sm.set("Resolve auto échoué : clique ↺ Resolve (" + str(_re_exc) + ")")
        else:
            # HDA absent → native fallback on the backend-resolved file.
            if not {fb_file!r}:
                raise RuntimeError(
                    "Le node 'flux_importer' n'existe pas dans ce Houdini (HDA non installée) "
                    "et aucun fichier n'a pu être résolu. Installe les HDA FLUX "
                    "ou réinstalle le shelf Houdini."
                )
            if not {fb_type!r}:
                raise RuntimeError("Extension non supportée par l'import natif : " + {fb_file!r})
            _node = _target.createNode({fb_type!r}, node_name="flux_import_" + _nm)
            # Find the file parm version-agnostically: a FileReference string parm,
            # else the first parm whose name mentions "file".
            _fp = None
            for _p in _node.parms():
                _t = _p.parmTemplate()
                try:
                    if (_t.type() == hou.parmTemplateType.String
                            and _t.stringType() == hou.stringParmType.FileReference):
                        _fp = _p; break
                except Exception:
                    pass
            if _fp is None:
                for _p in _node.parms():
                    if "file" in _p.name().lower():
                        _fp = _p; break
            if _fp is not None:
                _fp.set({fb_file!r})
            _node.setSelected(True, clear_all_selected=True)
            _resolved = {fb_file!r}
            _mode = "native"
        result = {{"ok": True, "node_path": _node.path(), "resolved_path": _resolved, "mode": _mode}}
    """)
    resp = _run_import(code, resolved_path, client)
    if resp.get("ok"):
        r = resp.get("result") or {}
        if not r.get("resolved_path"):
            log.warning(
                "create_flux_importer_node: node %s created but resolved_path is empty "
                "(check the asset exists for these tokens / FLUX reachable from Houdini)",
                r.get("node_path"),
            )
        log.info(
            "Created FLUX import node at %s (mode=%s, resolved=%s)",
            r.get("node_path"),
            r.get("mode"),
            r.get("resolved_path") or "<none>",
        )
    else:
        log.error("create_flux_importer_node failed: %s", resp.get("error"))
    return resp


def set_import_path(node_path: str, file_path: str | Path, *, client: HoudiniClient | None = None) -> dict[str, Any]:
    """Update the file path parameter on an existing Houdini import node.

    The correct parameter name is inferred from the file extension.
    Returns {"ok": True} or {"ok": False, "error": "..."}.
    """
    ext = _get_ext(file_path)
    entry = _EXT_MAP.get(ext)
    if entry is None:
        return {"ok": False, "error": f"Unsupported import extension: {ext}"}

    _, parm_name = entry
    if not parm_name:
        parm_name = "fileName"  # FBX fallback

    file_str = str(file_path).replace("\\", "/")
    code = textwrap.dedent(f"""\
        _node = hou.node({node_path!r})
        if _node is None:
            raise RuntimeError("Node not found: {node_path}")
        _node.parm({parm_name!r}).set({file_str!r})
        result = {{"ok": True, "node_path": {node_path!r}}}
    """)

    resp = _run_import(code, file_path, client)
    if resp.get("ok"):
        log.info("Updated import path on %s → %s", node_path, Path(file_path).name)
    else:
        log.error("set_import_path failed: %s", resp.get("error"))
    return resp


# Native import node types that can be re-pathed in place, mapped to the file
# extensions each one actually accepts. Keys are the node type's *core* name
# (namespace/version stripped), so versioned KineFX types match too. The File SOP
# set mirrors _EXT_MAP; flux_importer is intentionally absent — it is token-driven,
# not path-driven, so a selected flux_importer falls back to the HDA method.
_REPATHABLE_NODE_EXTS: dict[str, set[str]] = {
    "file": {".bgeo", ".bgeo.sc", ".geo", ".obj"},
    "alembic": {".abc"},
    "usdimport": {".usd", ".usda", ".usdc", ".usdz"},
    "usdcharacterimport": {".usd", ".usda", ".usdc", ".usdz"},
    "fbxcharacterimport": {".fbx"},
}


def set_path_on_selected_if_match(resolved_path: str | Path, *, client: HoudiniClient | None = None) -> dict[str, Any]:
    """Re-path the currently selected Houdini node when it fits *resolved_path*.

    "Open in Houdini" prefers this over creating a new node: if the user has an
    import node selected whose type accepts the imported file's extension, we just
    swap its file path instead of spawning a fresh node.

    Match rule: the selected node's *core* type name (namespace/version stripped)
    must be in ``_REPATHABLE_NODE_EXTS`` and the file's extension must be in that
    type's accepted set (see the map above).

    Returns:
        {"ok": True, "matched": True,  "node_path", "node_type", "mode": "replaced"}
            when a selected node matched and was re-pathed.
        {"ok": True, "matched": False, "reason": "..."}
            when there is no usable selection — caller then falls back to creating
            a node (HDA / native).
        {"ok": False, "error": "..."} on a Houdini communication error.

    A too-narrow match here is safe: it merely defers to the create path. Only a
    positively matched type is ever re-pathed, so an incompatible file is never set.
    """
    ext = _get_ext(resolved_path)
    file_str = str(resolved_path).replace("\\", "/")
    accept_map = repr({k: sorted(v) for k, v in _REPATHABLE_NODE_EXTS.items()})

    code = textwrap.dedent(f"""\
        _sel = hou.selectedNodes()
        if not _sel:
            result = {{"ok": True, "matched": False, "reason": "no selection"}}
        else:
            _node = _sel[0]
            # Core type name without namespace/version (e.g. kinefx::fbxcharacterimport::2.0
            # -> "fbxcharacterimport"), so versioned KineFX types still match.
            try:
                _core = _node.type().nameComponents()[2]
            except Exception:
                _core = _node.type().name()
            _accept = {accept_map}
            _exts = _accept.get(_core)
            if not _exts or {ext!r} not in _exts:
                result = {{"ok": True, "matched": False,
                           "reason": "selected node %r does not accept %s" % (_core, {ext!r})}}
            else:
                # Version-agnostic file parm: a FileReference string parm first,
                # else the first parm whose name mentions "file".
                _fp = None
                for _p in _node.parms():
                    _t = _p.parmTemplate()
                    try:
                        if (_t.type() == hou.parmTemplateType.String
                                and _t.stringType() == hou.stringParmType.FileReference):
                            _fp = _p; break
                    except Exception:
                        pass
                if _fp is None:
                    for _p in _node.parms():
                        if "file" in _p.name().lower():
                            _fp = _p; break
                if _fp is None:
                    result = {{"ok": True, "matched": False,
                               "reason": "no file parm on %s" % _node.path()}}
                else:
                    _fp.set({file_str!r})
                    result = {{"ok": True, "matched": True, "node_path": _node.path(),
                               "node_type": _core, "mode": "replaced"}}
    """)

    resp = _run_import(code, resolved_path, client)
    if not resp.get("ok"):
        log.error("set_path_on_selected_if_match failed: %s", resp.get("error"))
        return resp
    r = resp.get("result") or {}
    if r.get("matched"):
        log.info("Re-pathed selected node %s → %s", r.get("node_path"), Path(file_str).name)
    else:
        log.info("No matching selected node to re-path (%s) — falling back to create", r.get("reason"))
    return r


def move_to_local(
    file_path: str | Path, dest_folder: str | Path | None = None, *, client: HoudiniClient | None = None
) -> dict[str, Any]:
    """Copy *file_path* into a local folder, conflict-safe.

    *dest_folder* : an explicit local directory. When omitted, the copy lands in
    the current Houdini project's ``$HIP/sourceimages/`` (created if needed).
    On a name clash the copy is suffixed ``_1``, ``_2``… (never overwrites).

    Returns {"ok": True, "local_path": "...", "abs_path": "..."} or {"ok": False, "error": "..."}.
    """
    # A caller may hand us a portable "$FLUX/..." token (F2). Resolve it back to a
    # local absolute for the disk copy. from_flux_token is a no-op on plain paths.
    from core.paths import from_flux_token  # noqa: PLC0415 - loaded when used

    src = Path(from_flux_token(file_path))
    if not src.is_file():
        return {"ok": False, "error": f"Fichier introuvable : {src}"}

    rel_prefix: str | None = None
    if dest_folder:
        dest_dir = Path(dest_folder)
    else:
        hip_resp = (client or houdini_client).run("result = hou.hipFile.path()")
        if not hip_resp.get("ok"):
            return {"ok": False, "error": "Impossible de lire $HIP : " + hip_resp.get("error", "inconnu")}
        dest_dir = Path(hip_resp["result"]).parent / "sourceimages"
        rel_prefix = "$HIP/sourceimages"

    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "error": f"Dossier local invalide : {exc}"}

    dest = dest_dir / src.name
    if dest.exists():
        stem = src.name.split(".")[0]
        suffix = src.name[len(stem) :]  # keeps compound extensions (.bgeo.sc)
        n = 1
        while (dest_dir / f"{stem}_{n}{suffix}").exists():
            n += 1
        dest = dest_dir / f"{stem}_{n}{suffix}"

    try:
        shutil.copy2(src, dest)
    except OSError as exc:
        log.error("move_to_local copy failed: %s", exc)
        return {"ok": False, "error": str(exc)}

    local_path = f"{rel_prefix}/{dest.name}" if rel_prefix else str(dest)
    log.info("Copied %s → %s", src.name, local_path)
    return {"ok": True, "local_path": local_path, "abs_path": str(dest)}


def create_native_import_in_context(file_path: str | Path, *, client: HoudiniClient | None = None) -> dict[str, Any]:
    """Import *file_path* natively (no flux_importer HDA) in the active pane.

    The FLUX importer HDA is USD-specific: for a non-USD file (bgeo, abc, fbx, obj,
    …) "Open in Houdini" must skip it and drop a plain import node fitting the
    extension. This picks the pane's pwd() as target: /obj wraps in a Geometry
    node; a SOP network takes the node in-place; a LOP context falls back to
    /obj (LOP has no native importer for non-USD).

    Returns {"ok": True, "result": {"node_path", "mode", "resolved_path"}}.
    """
    ext = _get_ext(file_path)
    entry = _EXT_MAP.get(ext)
    if entry is None:
        return {"ok": False, "error": f"Extension non supportee par l'import natif : {ext}"}
    node_type, parm_name = entry
    file_str = str(file_path).replace("\\", "/")
    node_name = f"flux_import_{_node_name_from(file_path)}"
    objects = _import_objects(file_path, node_name, client)
    if objects is not None:
        return objects
    candidates = repr([parm_name, *list(_FALLBACK_FILE_PARMS)])

    # Skinned FBX = KineFX character import (same treatment as create_character_import_node).
    if ext == ".fbx":
        node_type = "kinefx::fbxcharacterimport"

    code = textwrap.dedent(f"""\
        import hou
        try:
            _pane = hou.ui.paneTabOfType(hou.paneTabType.NetworkEditor)
            _pwd  = _pane.pwd() if _pane else hou.node("/obj")
        except Exception:
            _pwd = hou.node("/obj")
        if _pwd is None:
            _pwd = hou.node("/obj")
        _cat = _pwd.childTypeCategory()
        # LOP has no native importer for non-USD: fall back to /obj so the file
        # still lands somewhere useful instead of an "incompatible" error.
        if _cat not in (hou.objNodeTypeCategory(), hou.sopNodeTypeCategory()):
            _pwd = hou.node("/obj")
            _cat = _pwd.childTypeCategory()
        if _cat == hou.objNodeTypeCategory():
            _net = _pwd.createNode("geo", node_name={node_name!r})
        else:
            _net = _pwd
        _node = _net.createNode({node_type!r}, node_name={node_name!r})
        # KineFX divides an FBX by 100 by default: keep the numbers of the file, as abc and obj do.
        if _node.parm("convertunits") is not None:
            _node.parm("convertunits").set(0)
        _set = False
        for _pn in {candidates}:
            if _pn and _node.parm(_pn) is not None:
                _node.parm(_pn).set({file_str!r}); _set = True; break
        # Version-agnostic fallback: a FileReference string parm, else any "file" parm.
        if not _set:
            for _p in _node.parms():
                _t = _p.parmTemplate()
                try:
                    if (_t.type() == hou.parmTemplateType.String
                            and _t.stringType() == hou.stringParmType.FileReference):
                        _p.set({file_str!r}); _set = True; break
                except Exception:
                    pass
        if not _set:
            for _p in _node.parms():
                if "file" in _p.name().lower():
                    _p.set({file_str!r}); _set = True; break
        _node.setSelected(True, clear_all_selected=True)
        _node.setDisplayFlag(True)
        if hasattr(_node, "setRenderFlag"):
            _node.setRenderFlag(True)
        result = {{"node_path": _node.path(), "mode": "native_" + {node_type!r},
                   "resolved_path": {file_str!r}, "file_set": _set}}
    """)
    resp = _run_import(code, file_path, client)
    if resp.get("ok"):
        r = resp.get("result") or {}
        log.info("Native import %s -> %s (%s)", Path(file_str).name, r.get("node_path"), r.get("mode"))
    else:
        log.error("create_native_import_in_context failed: %s", resp.get("error"))
    return resp


NEED_HDA = "FLUX_NEED_HDA"

# flux_importer parms set on a created node, in this order (project and source first:
# the menus below read them). Keys of library_import.importer_source_for_file.
IMPORTER_PARM_ORDER = (
    "project",
    "source_mode",
    "flux_type",
    "flux_name",
    "flux_ep",
    "flux_seq",
    "flux_shot",
    "flux_step",
    "flux_task",
    "flux_variant",
    "flux_version",
    "lib_item",
    "lib_version",
    "free_path",
)


def create_usd_context_import(
    file_path: str,
    probe: dict[str, Any],
    importer: dict[str, Any] | None = None,
    allow_fallback: bool = False,
    *,
    client: HoudiniClient | None = None,
) -> dict[str, Any]:
    """Import a USD file according to the active network pane (2026-09-17).

    * LOP network (/stage, lopnet): the LOP ``flux_importer`` HDA (same parms as in
      /obj, 2026-09-18) at ``probe_prim_path``, wired after the selected (else
      displayed) LOP, display flag moved to it; a plain Reference LOP without the HDA.
    * /obj or SOP network: the ``flux_importer`` HDA set from *importer* (parm values
      from features.importer.library_import.importer_source_for_file: tokens, USD
      library or free path) so the asset stays changeable (2026-09-17). Without
      the HDA: ``kinefx::usdcharacterimport`` when the stage has a skeleton, else
      ``usdimport``. /obj gets a new Geometry node to hold the SOP.
    *probe* comes from features.importer.usd_probe (backend pxr). *file_path* may be
    a portable ``$FLUX/...`` token: both node types expand variables.
    Returns {"ok", "result": {"node_path", "mode", "resolved_path"}} or {"ok": False, "error"}.
    Without the FLUX Import HDA of the context and *allow_fallback* off, nothing is
    created and the error starts with NEED_HDA + the Houdini version (2026-09-26:
    the plain Reference LOP fallback replaced FLUX Import silently); the caller installs
    the HDAs and calls again.
    """
    from features.importer.api import reference_prim_path  # noqa: PLC0415 - loaded when used

    file_str = str(file_path).replace("\\", "/")
    prim_path = reference_prim_path(probe)
    has_skel = bool(probe.get("has_skel"))
    importer_parms = dict(importer or {})
    name = re.sub(r"[^A-Za-z0-9_]", "_", probe.get("default_prim") or _node_name_from(file_path)) or "usd"

    code = textwrap.dedent(f"""\
        import hou
        try:
            _pane = hou.ui.paneTabOfType(hou.paneTabType.NetworkEditor)
            _pwd = _pane.pwd() if _pane else hou.node("/obj")
        except Exception:
            _pwd = hou.node("/obj")
        if _pwd is None:
            _pwd = hou.node("/obj")
        _cat = _pwd.childTypeCategory()
        _name = {name!r}
        if {bool(importer_parms)!r} and not {allow_fallback!r}:
            _hda_cat = (hou.lopNodeTypeCategory() if _cat == hou.lopNodeTypeCategory()
                        else hou.sopNodeTypeCategory() if _cat in (hou.objNodeTypeCategory(), hou.sopNodeTypeCategory())
                        else None)
            if _hda_cat is not None and _hda_cat.nodeType("flux_importer") is None:
                _v = hou.applicationVersion()
                raise RuntimeError({NEED_HDA!r} + " %d.%d" % (_v[0], _v[1]))
        if _cat == hou.lopNodeTypeCategory():
            _sel = [n for n in hou.selectedNodes() if n.parent() == _pwd]
            _prev = _sel[0] if _sel else _pwd.displayNode()
            _importer = {importer_parms!r}
            if _importer and hou.lopNodeTypeCategory().nodeType("flux_importer") is not None:
                # Same FLUX Import node as in /obj (2026-09-18): changeable asset,
                # reload on resolve (Houdini keeps stale USD files otherwise).
                _node = _pwd.createNode("flux_importer", node_name="flux_import_" + _name)
                if _prev is not None:
                    _node.setInput(0, _prev)
                for _pn in {IMPORTER_PARM_ORDER!r}:
                    if _pn in _importer and _node.parm(_pn) is not None:
                        _node.parm(_pn).set(_importer[_pn])
                _node.parm("prim_path").set({prim_path!r})
                _node.hdaModule().resolve_path(_node)
                _mode = "lop_flux_importer_" + str(_importer.get("source_mode", ""))
            else:
                _node = _pwd.createNode("reference", node_name="flux_ref_" + _name)
                _node.parm("filepath1").set({file_str!r})
                _node.parm("primpath1").set({prim_path!r})
                if _prev is not None:
                    _node.setInput(0, _prev)
                _mode = "lop_reference"
            if _prev is not None:
                _node.setPosition(_prev.position() + hou.Vector2(0, -1.2))
            _node.setDisplayFlag(True)
        elif _cat in (hou.objNodeTypeCategory(), hou.sopNodeTypeCategory()):
            _net = _pwd.createNode("geo", node_name="flux_" + _name) if _cat == hou.objNodeTypeCategory() else _pwd
            _importer = {importer_parms!r}
            if _importer and hou.sopNodeTypeCategory().nodeType("flux_importer") is not None:
                _node = _net.createNode("flux_importer", node_name="flux_import_" + _name)
                # Order matters: project and source first, the menus below read them.
                for _pn in {IMPORTER_PARM_ORDER!r}:
                    if _pn in _importer and _node.parm(_pn) is not None:
                        _node.parm(_pn).set(_importer[_pn])
                # .set() does not fire callbacks: resolve explicitly with the node's module.
                _node.hdaModule().resolve_path(_node)
                _mode = "sop_flux_importer_" + str(_importer.get("source_mode", ""))
            elif {has_skel!r}:
                _node = _net.createNode("kinefx::usdcharacterimport", node_name="flux_character_" + _name)
                _node.parm("usdsource").set("file")
                _node.parm("usdfile").set({file_str!r})
                _mode = "sop_character"
            else:
                _node = _net.createNode("usdimport", node_name="flux_usd_" + _name)
                for _pn in ("filepath1", "filepath", "file"):
                    if _node.parm(_pn) is not None:
                        _node.parm(_pn).set({file_str!r}); break
                _mode = "sop_usdimport"
            _node.setDisplayFlag(True)
            if hasattr(_node, "setRenderFlag"):
                _node.setRenderFlag(True)
        else:
            raise RuntimeError(
                "Contexte '" + _pwd.path() + "' incompatible avec un import USD : "
                "place-toi dans /stage (LOP), /obj ou un reseau SOP."
            )
        _node.setSelected(True, clear_all_selected=True)
        result = {{"node_path": _node.path(), "mode": _mode, "resolved_path": {file_str!r}}}
    """)
    resp = _run_import(code, file_path, client)
    if resp.get("ok"):
        r = resp.get("result") or {}
        log.info("USD context import %s -> %s (%s)", Path(file_str).name, r.get("node_path"), r.get("mode"))
    else:
        log.error("create_usd_context_import failed: %s", resp.get("error"))
    return resp


# Files a Houdini LOP (Reference / Payload / Sublayer) can load directly: USD plus
# the formats Houdini 22 registers as USD file format plugins (checked in hython:
# Sdf.FileFormat.FindAllFileFormatExtensions). Geometry files are translated on the
# fly by Houdini, so no import SOP is needed in /stage.
LOP_FILE_EXTS: frozenset[str] = frozenset(
    {
        ".usd",
        ".usda",
        ".usdc",
        ".usdz",
        ".abc",
        ".bgeo",
        ".bgeo.sc",
        ".geo",
        ".obj",
        ".fbx",
        ".vdb",
        ".gltf",
        ".glb",
        ".ply",
        ".stl",
    }
)

LOP_IMPORT_MODES = ("auto", "reference", "payload", "sublayer")


def import_into_lop(
    file_path: str, mode: str = "auto", abs_path: str | None = None, *, client: HoudiniClient | None = None
) -> dict[str, Any]:
    """Load *file_path* in a LOP network as a Reference, a Payload or a Sublayer.

    *mode*:
      * ``reference`` / ``payload`` / ``sublayer``: explicit. When the selected LOP is
        already of that kind (Reference LOP for reference and payload, Sublayer LOP),
        the file is added to it as a new entry (or fills its empty last entry), unless
        the node already has this file (``mode`` = ``lop_present``, nothing changes);
        otherwise a new LOP is created, wired after the selection (else the display
        node). Outside a LOP network the node goes to the selected LOP's network,
        else /stage.
      * ``auto`` ("Open in Houdini"): only acts in a LOP context. Adds to a selected
        Reference / Sublayer LOP (keeping its entry type), else references a
        non-USD file. A USD file without such a selection is left to the flux_importer
        flow: returns ``{"handled": False}``.

    *file_path* is what the node stores (may be a portable ``$FLUX/...`` token, the
    parm expands it); *abs_path* is the local file used to probe a USD default prim.
    Returns {"ok", "result": {"handled", "node_path", "mode", "entry", "resolved_path"}}.
    """
    if mode not in LOP_IMPORT_MODES:
        return {"ok": False, "error": f"Mode d'import LOP inconnu : {mode}"}
    ext = _get_ext(file_path)
    if ext not in LOP_FILE_EXTS:
        if mode == "auto":
            return {"ok": True, "result": {"handled": False, "reason": f"{ext} not LOP-readable"}}
        return {"ok": False, "error": f"Extension non lisible par un LOP : {ext}"}

    is_usd = ext in {".usd", ".usda", ".usdc", ".usdz"}
    prim_path = "/" + _node_name_from(file_path)
    if is_usd and abs_path:
        from features.importer.api import probe_usd, reference_prim_path  # noqa: PLC0415 - loaded when used

        try:
            prim_path = reference_prim_path(probe_usd(abs_path))
        except Exception as exc:  # noqa: BLE001 - a probe failure must not block the import
            log.warning("USD probe failed for %s: %s", abs_path, exc)
    file_str = str(file_path).replace("\\", "/")
    name = _node_name_from(file_path)

    code = textwrap.dedent(f"""\
        import os
        import hou
        _mode = {mode!r}
        _lop = hou.lopNodeTypeCategory()
        _net = None
        try:
            _pane = hou.ui.paneTabOfType(hou.paneTabType.NetworkEditor)
            _pwd = _pane.pwd() if _pane else None
        except Exception:
            _pwd = None
        if _pwd is not None and _pwd.childTypeCategory() == _lop:
            _net = _pwd
        _lsel = [n for n in hou.selectedNodes() if n.type().category() == _lop]
        if _net is None and _lsel:
            _net = _lsel[0].parent()
        if _net is None and _mode != "auto":
            _net = hou.node("/stage")
        result = {{"handled": False, "reason": "not a LOP context"}}
        if _net is not None:
            _sel = [n for n in _lsel if n.parent() == _net]
            _sel = _sel[0] if _sel else None
            try:
                _core = _sel.type().nameComponents()[2] if _sel is not None else ""
            except Exception:
                _core = _sel.type().name() if _sel is not None else ""
            if _mode == "auto":
                _want = _core if _core in ("reference", "sublayer") else ("" if {is_usd!r} else "reference")
            else:
                _want = "sublayer" if _mode == "sublayer" else "reference"
            _add = bool(_want) and _core == _want
            _present = 0
            if _add:
                _file = os.path.normcase(os.path.normpath(hou.text.expandString({file_str!r})))
                for _k in range(1, _sel.parm("num_files").eval() + 1):
                    if os.path.normcase(os.path.normpath(_sel.parm("filepath%d" % _k).eval())) == _file:
                        _present = _k
            if _present:
                result = {{"handled": True, "node_path": _sel.path(), "entry": _present,
                           "mode": "lop_present", "resolved_path": {file_str!r}}}
            elif _want:
                if _add:
                    _node = _sel
                else:
                    _prefix = {{"reference": "flux_ref_", "payload": "flux_payload_",
                                "sublayer": "flux_sublayer_"}}.get(_mode, "flux_ref_")
                    _node = _net.createNode(_want, node_name=_prefix + {name!r})
                    _prev = _sel if _sel is not None else _net.displayNode()
                    if _prev is not None and _prev != _node:
                        _node.setInput(0, _prev)
                        _node.setPosition(_prev.position() + hou.Vector2(0, -1.2))
                # New entry, or the empty last one (a fresh node has one empty entry).
                _np = _node.parm("num_files")
                _n = _np.eval()
                _last = _node.parm("filepath%d" % _n).eval().strip() if _n else "x"
                if _last:
                    _np.set(_n + 1)
                    _i = _n + 1
                else:
                    _i = _n
                _node.parm("filepath%d" % _i).set({file_str!r})
                if _want == "reference":
                    if _mode == "payload":
                        _rt = "payload"
                    elif _mode == "reference":
                        _rt = "file"
                    else:
                        # auto: follow the node's previous entry (payload stays payload).
                        _prt = _node.parm("reftype%d" % (_i - 1)) if _i > 1 else None
                        _rt = _prt.eval() if _prt is not None and _prt.eval() in ("file", "payload") else "file"
                    _node.parm("reftype%d" % _i).set(_rt)
                    _node.parm("primpath%d" % _i).set({prim_path!r})
                    _kind = "payload" if _rt == "payload" else "reference"
                else:
                    _kind = "sublayer"
                if not _add:
                    _node.setDisplayFlag(True)
                _node.setSelected(True, clear_all_selected=True)
                result = {{"handled": True, "node_path": _node.path(), "entry": _i,
                           "mode": "lop_" + _kind + ("_added" if _add else "_created"),
                           "resolved_path": {file_str!r}}}
            else:
                result = {{"handled": False, "reason": "USD without Reference/Sublayer selected"}}
    """)
    resp = _run_import(code, file_path, client)
    if resp.get("ok"):
        r = resp.get("result") or {}
        if r.get("handled"):
            log.info(
                "LOP import %s -> %s (%s, entry %s)",
                Path(file_str).name,
                r.get("node_path"),
                r.get("mode"),
                r.get("entry"),
            )
    else:
        log.error("import_into_lop failed: %s", resp.get("error"))
    return resp
