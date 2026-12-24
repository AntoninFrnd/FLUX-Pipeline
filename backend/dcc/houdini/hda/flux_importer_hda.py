"""
FLUX — Houdini Importer HDA.

Two responsibilities:
  1. _MODULE_FUNCTIONS: the Python code of the HDA (its PythonModule section), run
                      inside Houdini. It reads the folders of the project: neither the
                      menus nor the loading need FLUX.

  2. build_hda()    — Creates the HDA programmatically in a running Houdini instance
                      via houdini_client.run(). Saves it to an .hda file.
"""

from __future__ import annotations

from core.logger import get_logger
from dcc.houdini.client import houdini_client
from dcc.houdini.hda.hda_common import READER_CODE
from dcc.houdini.project_root import PROJECT_ROOT_CODE

log = get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Python module embedded in the HDA  (runs inside Houdini — stdlib only)
# ─────────────────────────────────────────────────────────────────────────────

_MODULE_FUNCTIONS: str = PROJECT_ROOT_CODE + READER_CODE + '''
import shutil

_ENTITY = {"asset": ("type", "name"), "shot": ("ep", "seq", "shot")}
_PUBLISH = ("step", "task", "variant")


# -- menus of a publish: each one lists the folders under the choices above it --

def _entity(node):
    """The choices of the kind shown: {"kind", "type", "name", "step"...}."""
    kind = _pval(node, "flux_kind") or "asset"
    entity = {"kind": kind}
    for key in _ENTITY[kind] + _PUBLISH:
        entity[key] = _pval(node, "flux_" + key)
    return entity

def _choices(node, level, empty="rien de publie"):
    project = project_dir(node)
    if project is None:
        return _items([], "projet introuvable")
    return _items(choices(project, _entity(node), level), empty)

def menu_type(node):
    return _choices(node, "type")

def menu_name(node):
    return _choices(node, "name", "choisis un type")

def menu_ep(node):
    project = project_dir(node)
    episodes = choices(project, _entity(node), "ep") if project is not None else []
    return ["", "(aucun)"] + (_items(episodes, "") if episodes else [])

def menu_seq(node):
    return _choices(node, "seq")

def menu_shot(node):
    return _choices(node, "shot", "choisis une sequence")

def menu_step(node):
    return _choices(node, "step")

def menu_task(node):
    return _choices(node, "task", "choisis un step")

def menu_variant(node):
    return _choices(node, "variant", "choisis une task")

def menu_version(node):
    project = project_dir(node)
    return _items(versions(project, _entity(node)) if project is not None else [], LIVE)

def _sync_kind(node):
    """A node created with a sequence ("Open in") shows the fields of a shot."""
    if _pval(node, "flux_seq") and not _pval(node, "flux_name"):
        _set(node, "flux_kind", "shot")

def on_kind_change(node):
    """Asset <-> shot: the steps differ, so step and task go back to the first ones offered."""
    if project_dir(node) is not None:
        for level in ("step", "task"):
            _set(node, "flux_" + level, _choices(node, level)[0])
    resolve_path(node)


# -- menus of the assembled files: Type, then Classe (assets) or Sequence (shots), then the element --

def _shown_files(node):
    """The assembled files that match the filters."""
    kind = _pval(node, "lib_kind")
    wanted_type = _pval(node, "lib_type") if kind == "asset" else ""
    wanted_seq = _pval(node, "lib_seq") if kind == "shot" else ""
    shown = []
    for item in _assembled(node):
        if item["kind"] == kind and wanted_type in ("", item["type"]) and wanted_seq in ("", item["seq"]):
            shown.append(item)
    return shown

def _element(node):
    """The assembled file picked in the menu, None when there is none."""
    key = _pval(node, "lib_item")
    return next((item for item in _assembled(node) if item["key"] == key), None)

def menu_lib_type(node):
    types = sorted({item["type"] for item in _assembled(node) if item["kind"] == "asset"})
    return ["", "Tous"] + (_items(types, "") if types else [])

def menu_lib_seq(node):
    seqs = sorted({item["seq"] for item in _assembled(node) if item["kind"] == "shot"})
    return ["", "Toutes"] + (_items(seqs, "") if seqs else [])

def menu_lib_item(node):
    # Nothing is picked for the artist: the first line is empty.
    out = ["", "(choisir un element)"]
    for item in _shown_files(node):
        out += [item["key"], item["name"]]
    return out if len(out) > 2 else ["", "rien d'assemble ici"]

def on_lib_filter(node):
    """A filter changed: the element stays when it still matches, else none is picked."""
    keys = [item["key"] for item in _shown_files(node)]
    if project_dir(node) is not None and _pval(node, "lib_item") not in keys:
        _set(node, "lib_item", "")
    resolve_path(node)

def _show_filters_of(node, item):
    """The filters follow an element set by "Open in"; an empty filter already shows it."""
    _set(node, "lib_kind", item["kind"])
    for name, value in (("lib_type", item["type"]), ("lib_seq", item["seq"])):
        if _pval(node, name) not in ("", value):
            _set(node, name, value)


# -- loading --

def resolve_path(node):
    """Find the file of the choices and load it. A project out of reach leaves the import as it is."""
    source = _pval(node, "source_mode") or "tokens"
    if source == "file":
        _load_free_path(node)
    elif project_dir(node) is None:
        _status(node, "Projet introuvable sur cette machine : import garde")
    elif source == "library":
        _load_assembled(node)
    else:
        _load_publish(node)

def _load_free_path(node):
    path = _pval(node, "free_path")
    if path and os.path.isfile(_flux_full_path(path)):
        _load(node, path)
    else:
        _unload(node, "Fichier introuvable : " + path)

def _load_assembled(node):
    item = _element(node)
    if item is None:
        _unload(node, "Choisis un element")
        return
    _show_filters_of(node, item)
    _load(node, item["path"], is_shot=item["kind"] == "shot")

def _load_publish(node):
    _sync_kind(node)
    version = _pval(node, "flux_version") or LIVE
    file = published_file(project_dir(node), _entity(node), version)
    if file is None:
        _unload(node, "Rien de publie pour ces choix (%s)" % version)
    else:
        _load(node, file.as_posix())

def _unload(node, reason):
    _set(node, "resolved_path", "")
    _set(node, "usd_character", 0)
    _status(node, reason)

def _load(node, path, is_shot=False):
    full_path = _flux_full_path(path)
    is_character, prim_path = (False, "") if is_shot else usd_content(full_path)
    _set(node, "resolved_path", flux_scene_path(path))
    _set(node, "usd_character", int(is_character))
    # A shot is a whole scene: a stage puts it under its own layers, not under a prim.
    _set(node, "as_sublayer", int(is_shot))
    if prim_path and _pval(node, "prim_auto") != "0":
        _set(node, "prim_path", prim_path)
    _reload(node, ("reference", "sublayer", "usd_import", "abc_import", "file_import", "char_import"))
    _status(node, "OK  %s%s" % (os.path.basename(full_path), "  personnage" if is_character else ""))

def _free_name(folder, name):
    """*name*, or name_1, name_2... : a file already there is never replaced."""
    stem, dot, extension = name.partition(".")
    free, number = name, 0
    while os.path.exists(os.path.join(folder, free)):
        number += 1
        free = "%s_%d%s%s" % (stem, number, dot, extension)
    return free

def copy_to_scene(node):
    """Copy the file beside the scene, for a scene that must open without the project."""
    import hou
    source = _flux_full_path(_pval(node, "resolved_path"))
    if not os.path.isfile(source):
        _status(node, "Aucun fichier charge")
    elif os.path.splitext(source)[1].lower() in USD_FORMATS:
        _status(node, "Un USD reste dans le projet : il lit d'autres fichiers a cote de lui")
    else:
        folder = os.path.join(hou.text.expandString("$HIP"), "sourceimages")
        os.makedirs(folder, exist_ok=True)
        name = _free_name(folder, os.path.basename(source))
        shutil.copy2(source, os.path.join(folder, name))
        _set(node, "resolved_path", "$HIP/sourceimages/" + name)
        _status(node, "Copie dans sourceimages, a cote de la scene")

def on_loaded(node):
    import hou
    flux_set_job(hou.hipFile.path())
    # A file copied beside the scene stays the one that is read.
    if "$HIP" not in node.parm("resolved_path").unexpandedString():
        resolve_path(node)
'''


# ─────────────────────────────────────────────────────────────────────────────
# HDA build script  (string executed inside Houdini via houdini_client.run())
# ─────────────────────────────────────────────────────────────────────────────

def _build_code(hda_path: str) -> str:
    """Return the Python code string that creates the HDA inside Houdini."""

    # FLUX logo used as the HDA node icon (embedded as a section → portable).
    from pathlib import Path as _P
    icon_path = str(_P(__file__).parents[3] / "resources" / "shelves" / "houdini" / "flux_hda.svg")

    # Keep the artists' settings when the HDA is rebuilt (live 2026-09-18).
    from dcc.houdini.hda.preserve_instances import RESTORE, snapshot
    _snapshot = snapshot("hou.sopNodeTypeCategory()", "flux_importer")

    return f'''
import hou
{_snapshot}
_HDA_PATH = {hda_path!r}
_ICON_PATH = {icon_path!r}
_NODE_NAME = "flux_importer"
_LABEL     = "FLUX Import"
_CATEGORY  = hou.sopNodeTypeCategory()

# ── 1. Create a temporary geo container ──────────────────────────────────────
_obj = hou.node("/obj") or hou.node("/").createNode("obj")
_geo = _obj.createNode("geo", "__flux_importer_build__")
_geo.deleteItems(_geo.children())  # remove default nodes

# ── 2. Create a subnet SOP to become the HDA ─────────────────────────────────
_sub = _geo.createNode("subnet", _NODE_NAME)

# ── 3. Build parameter interface ──────────────────────────────────────────────
_ptg = hou.ParmTemplateGroup()
_PY = hou.scriptLanguage.Python

def _menu_str(name, label, default, menu_fn, help_txt):
    """StringParmTemplate with a dynamic item generator that calls hou.phm()."""
    t = hou.StringParmTemplate(
        name, label, 1,
        default_value=(default,),
        string_type=hou.stringParmType.Regular,
        help=help_txt,
    )
    # Houdini 22 runs the bracketed Python item-generator as an EXPRESSION (it must
    # evaluate to the flat menu list) — a leading `return` is a SyntaxError there.
    t.setItemGeneratorScript(f"hou.phm().{{menu_fn}}(kwargs[\\'node\\'])")
    t.setItemGeneratorScriptLanguage(_PY)
    t.setScriptCallback("hou.phm().resolve_path(kwargs[\\'node\\'])")
    t.setScriptCallbackLanguage(_PY)
    return t

def _only(t, mode):
    t.setConditional(hou.parmCondType.HideWhen, "{{ source_mode != " + mode + " }}")
    return t

_ptg.append(hou.SeparatorParmTemplate("sep_pipeline"))

# Project — changing it also re-resolves
_ptg.append(_menu_str("project",      "Project",   "",     "menu_project",  "FLUX project name"))

# Source (2026-09-17): task publish by tokens, USD library, or any file.
_src = hou.MenuParmTemplate(
    "source_mode", "Source", ("tokens", "library", "file"),
    menu_labels=("Publish (tokens)", "Bibliotheque USD", "Chemin libre"),
    default_value=0,
    script_callback="hou.phm().resolve_path(kwargs[\\'node\\'])",
    script_callback_language=_PY,
    help="Where the file comes from",
)
_ptg.append(_src)

_fk = hou.MenuParmTemplate(
    "flux_kind", "Entite", ("asset", "shot"), menu_labels=("Asset", "Shot"), default_value=0,
    script_callback="hou.phm().on_kind_change(kwargs[\\'node\\'])",
    script_callback_language=_PY, help="Asset (type + name) or shot ([ep] + seq + shot)",
)
_ptg.append(_only(_fk, "tokens"))

def _kind_only(t, kind):
    t.setConditional(hou.parmCondType.HideWhen, "{{ source_mode != tokens }} {{ flux_kind != " + kind + " }}")
    return t

_ptg.append(_kind_only(_menu_str("flux_type", "Type", "", "menu_type", "Asset type (char, prop, set...)"), "asset"))
_ptg.append(_kind_only(_menu_str("flux_name", "Name", "", "menu_name", "Asset name of that type"), "asset"))
_ptg.append(_kind_only(_menu_str("flux_ep",   "Episode",  "", "menu_ep",   "Episode (empty when the project has none)"), "shot"))
_ptg.append(_kind_only(_menu_str("flux_seq",  "Sequence", "", "menu_seq",  "Sequence number (010)"), "shot"))
_ptg.append(_kind_only(_menu_str("flux_shot", "Shot",     "", "menu_shot", "Shot number of the sequence (0010)"), "shot"))
_ptg.append(_only(_menu_str("flux_step",    "Step",    "",     "menu_step",    "Step of the entity (modeling, anim...)"), "tokens"))
_ptg.append(_only(_menu_str("flux_task",    "Task",    "",     "menu_task",    "Task of the step"), "tokens"))
_ptg.append(_only(_menu_str("flux_variant", "Variant", "main", "menu_variant", "Variant folder on disk (main first)"), "tokens"))
_ptg.append(_only(_menu_str("flux_version", "Version", "live", "menu_version", "live follows new publishes, vNNN is frozen"), "tokens"))

_lib_cb = "hou.phm().on_lib_filter(kwargs[\'node\'])"
_kind = hou.MenuParmTemplate(
    "lib_kind", "Type", ("asset", "decor", "shot"),
    menu_labels=("Asset", "Decor", "Shot"), default_value=0,
    script_callback=_lib_cb, script_callback_language=_PY,
    help="What to import from the USD library",
)
_ptg.append(_only(_kind, "library"))
_cls = _menu_str("lib_type", "Type", "", "menu_lib_type", "Asset type (empty = all)")
_cls.setScriptCallback(_lib_cb)
_cls.setConditional(hou.parmCondType.HideWhen, "{{ source_mode != library }} {{ lib_kind != asset }}")
_ptg.append(_cls)
_seq = _menu_str("lib_seq", "Sequence", "", "menu_lib_seq", "Sequence of the shot (empty = all)")
_seq.setScriptCallback(_lib_cb)
_seq.setConditional(hou.parmCondType.HideWhen, "{{ source_mode != library }} {{ lib_kind != shot }}")
_ptg.append(_seq)
_ptg.append(_only(_menu_str("lib_item",    "Element",   "",     "menu_lib_item",    "Asset, decor or shot of the USD library"), "library"))

_fp = hou.StringParmTemplate(
    "free_path", "Fichier", 1, default_value=("",),
    string_type=hou.stringParmType.FileReference,
    script_callback="hou.phm().resolve_path(kwargs[\\'node\\'])",
    script_callback_language=_PY,
    help="Any file ($JOB/... recommended)",
)
_ptg.append(_only(_fp, "file"))

# Set by resolve: 1 = USD with a skeleton -> KineFX character import (mesh, skeleton, anim).
_ptg.append(hou.ToggleParmTemplate("usd_character", "Character USD", default_value=False,
                                   is_hidden=True))

# Viewport geometry (2026-09-18, same menu as the /stage importer): light proxy or render mesh.
_ptg.append(hou.MenuParmTemplate(
    "geo_display", "Geometrie", ("proxy", "render"),
    menu_labels=("Proxy (leger)", "Geo complete"), default_value=0,
    help="USD only. Proxy: the purpose=proxy mesh. Geo complete: the purpose=render mesh.",
))

_ptg.append(hou.SeparatorParmTemplate("sep_resolved"))

# Resolved path — display only (no callback, no menu)
_rp = hou.StringParmTemplate(
    "resolved_path", "Resolved Path", 1,
    default_value=("",),
    string_type=hou.stringParmType.Regular,
    help="Absolute path resolved from tokens (auto-updated on parm change)",
)
_ptg.append(_rp)

# Resolve button — explicit re-resolve (after a new publish)
_btn_resolve = hou.ButtonParmTemplate(
    "btn_resolve", "↺  Resolve",
    script_callback="hou.phm().resolve_path(kwargs[\\'node\\'])",
    script_callback_language=_PY,
    help="Re-resolve the pipeline path from current tokens",
)
_ptg.append(_btn_resolve)

_ptg.append(hou.SeparatorParmTemplate("sep_options"))

_ptg.append(hou.ButtonParmTemplate(
    "btn_move_local", "Copier a cote de la scene",
    script_callback="hou.phm().copy_to_scene(kwargs[\\'node\\'])",
    script_callback_language=_PY,
    help="Copies the file in $HIP/sourceimages, for a scene that must open without the project",
))

_ptg.append(hou.SeparatorParmTemplate("sep_status"))

# Status label
_ptg.append(hou.StringParmTemplate(
    "status_msg", "Status", 1,
    default_value=("",),
    string_type=hou.stringParmType.Regular,
    help="Last operation result",
))

_sub.setParmTemplateGroup(_ptg)

# ── 4. Create internal import nodes ──────────────────────────────────────────
_usd  = _sub.createNode("usdimport", "usd_import")
_abc  = _sub.createNode("alembic",   "abc_import")
_file = _sub.createNode("file",      "file_import")
_char = _sub.createNode("kinefx::usdcharacterimport", "char_import")
_char.parm("usdsource").set("file")
_char.parm("usdfile").setExpression('chs("../resolved_path")', hou.exprLanguage.Hscript)
_sw   = _sub.createNode("switch",    "format_switch")
# Purpose filter follows the Geometrie menu (chs on a menu parm returns its token).
for _pn in (_usd, _char):
    if _pn.parm("purpose") is not None:
        _pn.parm("purpose").setExpression('chs("../geo_display")', hou.exprLanguage.Hscript)

# Wire: 0=USD, 1=ABC, 2=File, 3=USD character (mesh with boneCapture)
_sw.setInput(0, _usd)
_sw.setInput(1, _abc)
_sw.setInput(2, _file)
_sw.setInput(3, _char, 0)

# Path expressions reference the HDA parameter via ch().
# Parm names drift across Houdini versions (usdimport: filepath vs filepath1),
# so bind the first parm that actually exists instead of hardcoding one.
def _bind_path(_n, _candidates):
    for _pn in _candidates:
        _p = _n.parm(_pn)
        if _p is not None:
            # resolved_path lives on the HDA node itself (one level up from these
            # internal SOPs). Use chs() in the HSCRIPT expression language: chs()
            # in the PYTHON language does NOT resolve relative parm paths and would
            # silently return "" (→ empty filepath, nothing imports).
            _p.setExpression('chs("../resolved_path")', hou.exprLanguage.Hscript)
            return _pn
    raise RuntimeError(
        "No file parm found on " + _n.type().name() + " (tried " + ", ".join(_candidates) + ")"
    )

_bind_path(_usd,  ["filepath1", "filepath", "file"])
_bind_path(_abc,  ["fileName", "filename", "file"])
_bind_path(_file, ["file", "filename"])

# Switch driven by file extension. This must be a PYTHON expression (it needs the
# dict/branch logic), so it reads resolved_path via hou.pwd().parent().parm(...)
# rather than chs() (chs() in Python does not resolve relative parm paths). The
# None-guards are what stop the "'NoneType' object has no attribute 'eval'" crash:
# hou.pwd() or the parm can be momentarily unavailable during cook — return 0 (USD)
# instead of raising. resolved_path now always exists on the HDA (interface is
# persisted into the definition below), so this resolves to the real path.
_sw.parm("input").setExpression("""
_n = hou.pwd().parent() if hou.pwd() else None
_p = _n.parm("resolved_path") if _n else None
_ext = (_p.eval() if _p else "").lower()
if _ext.endswith(".bgeo.sc"):
    _ext = ".bgeo.sc"
else:
    import os
    _ext = os.path.splitext(_ext)[1]
_idx = {{"usd":0,"usda":0,"usdc":0,"usdz":0,".usd":0,".usda":0,".usdc":0,".usdz":0,
         "abc":1,".abc":1,
         "bgeo":2,".bgeo":2,".bgeo.sc":2,"geo":2,".geo":2,"obj":2,".obj":2,"fbx":2,".fbx":2}}.get(_ext, 0)
_ch = _n.parm("usd_character") if _n else None
if _idx == 0 and _ch is not None and _ch.eval():
    return 3
return _idx
""".strip(), hou.exprLanguage.Python)

# Output connector — expose the switch output
_out = _sub.createNode("output", "OUT")
_out.setInput(0, _sw)

# Outputs 2 and 3: rest skeleton and animated skeleton of a USD character
# (empty for any other source, so wiring them never errors).
_empty = _sub.createNode("null", "no_skeleton")
_char_expr = 'ch("../usd_character")'
for _i, _nm in ((1, "skeleton"), (2, "animated_skeleton")):
    _swk = _sub.createNode("switch", "switch_" + _nm)
    _swk.setInput(0, _empty)
    _swk.setInput(1, _char, _i)
    _swk.parm("input").setExpression(_char_expr, hou.exprLanguage.Hscript)
    _o = _sub.createNode("output", "OUT_" + _nm)
    _o.parm("outputidx").set(_i)
    _o.setInput(0, _swk)
_sub.layoutChildren()

# ── 5. Convert subnet → HDA ───────────────────────────────────────────────────
_asset = _sub.createDigitalAsset(
    name=_NODE_NAME,
    hda_file_name=_HDA_PATH,
    description=_LABEL,
    min_num_inputs=0,
    max_num_inputs=0,
    version="1.0",
)

# ── 6. Inject PythonModule into the HDA definition ───────────────────────────
_hda_def = hou.hdaDefinition(_CATEGORY, _NODE_NAME, _HDA_PATH)
_pm_code = {_MODULE_FUNCTIONS!r}
if "PythonModule" in _hda_def.sections():
    _hda_def.sections()["PythonModule"].setContents(_pm_code)
else:
    _hda_def.addSection("PythonModule", _pm_code)

# Set OnCreated / OnLoaded events. Without "<section>/IsPython" Houdini runs them as
# HScript ("Unknown command: hou.phm") and the node never resolves itself.
for _sec in ("PythonModule", "OnCreated", "OnLoaded"):
    _hda_def.setExtraFileOption(_sec + "/IsPython", True)
    _hda_def.setExtraFileOption(_sec + "/IsScript", True)

if "OnCreated" in _hda_def.sections():
    _hda_def.sections()["OnCreated"].setContents("kwargs[\\'type\\'].hdaModule().on_created(kwargs[\\'node\\'])")
else:
    _hda_def.addSection("OnCreated", "kwargs[\\'type\\'].hdaModule().on_created(kwargs[\\'node\\'])")

if "OnLoaded" in _hda_def.sections():
    _hda_def.sections()["OnLoaded"].setContents("kwargs[\\'type\\'].hdaModule().on_loaded(kwargs[\\'node\\'])")
else:
    _hda_def.addSection("OnLoaded", "kwargs[\\'type\\'].hdaModule().on_loaded(kwargs[\\'node\\'])")

# Persist the parameter interface into the definition. createDigitalAsset does
# NOT reliably capture the subnet's spare parms in every Houdini build — it can
# emit a default, EMPTY DialogScript, so the token parms and resolved_path go
# missing and chs("../resolved_path") resolves to nothing (empty path → nothing
# imports, and the old expression crashed on the missing parm). Set the group on
# the definition explicitly and save so installFile loads the full interface.
_hda_def.setParmTemplateGroup(_ptg)

# Embed the FLUX logo as the node icon (portable: stored in the .hda itself).
try:
    import os as _os
    if _ICON_PATH and _os.path.isfile(_ICON_PATH):
        with open(_ICON_PATH, "rb") as _icf:
            _icon_bytes = _icf.read()
        # Houdini 22's HDASection has no setBinaryContents — setContents accepts the
        # raw PNG bytes and stores them as the section payload.
        if "IconSVG" not in _hda_def.sections():
            _hda_def.addSection("IconSVG", _icon_bytes)
        else:
            _hda_def.sections()["IconSVG"].setContents(_icon_bytes)
        _hda_def.setIcon("opdef:.?IconSVG")
except Exception:
    pass  # icon is cosmetic — never fail the build over it

_hda_def.save(_HDA_PATH)

# ── 7. Install and clean up ───────────────────────────────────────────────────
hou.hda.installFile(_HDA_PATH, "Scanned Asset Library Directories", change_oplibraries_file=False)
_geo.destroy()
{RESTORE}
result = {{"ok": True, "path": _HDA_PATH, "node_type": _NODE_NAME}}
'''


def build_hda(hda_path: str) -> dict:
    """Build the FLUX Importer HDA in the running Houdini instance.

    Creates all parameters, internal nodes, switch logic, and embeds the
    Python module. Saves the result to *hda_path* (absolute path, .hda).

    Returns {"ok": True, "path": hda_path} or {"ok": False, "error": "..."}.
    """
    code = _build_code(hda_path)
    log.info("Building FLUX Importer HDA → %s", hda_path)
    resp = houdini_client.run(code)
    if resp.get("ok"):
        log.info("HDA built successfully: %s", hda_path)
    else:
        log.error("HDA build failed: %s", resp.get("error"))
    return resp
