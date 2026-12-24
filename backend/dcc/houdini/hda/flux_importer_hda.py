"""
FLUX — Houdini Importer HDA.

Two responsibilities:
  1. _MODULE_FUNCTIONS: the Python code of the HDA (its PythonModule section), run
                      inside Houdini, only stdlib + hou. FLUX resolves the paths and
                      lists the menus over HTTP; the loaded file needs no FLUX.

  2. build_hda()    — Creates the HDA programmatically in a running Houdini instance
                      via houdini_client.run(). Saves it to an .hda file.
"""

from __future__ import annotations

from core.logger import get_logger
from dcc.houdini.client import houdini_client
from dcc.houdini.hda.hda_common import MODULE_BASE

log = get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Python module embedded in the HDA  (runs inside Houdini — stdlib only)
# ─────────────────────────────────────────────────────────────────────────────

_MODULE_FUNCTIONS: str = MODULE_BASE + '''
import threading

# Resolve opens the USD in the backend (skeleton probe, component): the first pxr import
# of the sidecar alone can exceed the menus' 1.5 s, and a timeout emptied the path
# (live 2026-09-26: a token import resolved to nothing).
_RESOLVE_TIMEOUT = 20.0
_MENU_TIMEOUT = 1.5

def _set_status(node, msg):
    p = node.parm("status_msg")
    if p is not None: p.set(msg)


# ── menu helpers ──────────────────────────────────────────────────────────────
# Called by each parameter\'s Item Generator Script:
#   return hou.phm().menu_xxx(kwargs["node"])
# Houdini expects a flat list: [value1, label1, value2, label2, ...]

def _pval(node, name):
    """Safe parm read — returns '' if the parm doesn't exist."""
    p = node.parm(name)
    return p.eval() if p is not None else ""

def _listed(field, empty, path, **params):
    """fetch of _cached: one *field* of a FLUX answer, *empty* without answer."""
    def _fetch():
        r = _get(path, _timeout=_MENU_TIMEOUT, **params)
        return r.get(field, empty), not r.get("_offline")
    return _fetch

def _projects():
    return _cached("projects", _listed("projects", [], "/dcc/houdini/importer/tokens"))

def _project_tokens(project):
    if not project: return {}
    return _cached("tokens:" + project, _listed("tokens", {}, "/dcc/houdini/importer/tokens", project=project))

def _tokens(node):
    return _project_tokens(_pval(node, "project"))

def menu_project(node):
    return _menu(_projects(), "no projects")

# ADR 0097 entity: kind asset (type + name) or shot ([ep] + seq + shot), then
# step / task / variant (folders on disk) / version (live or vNNN on disk).
ENTITY_PARMS = ("type", "name", "ep", "seq", "shot", "step", "task", "variant")

def _is_shot(node):
    p = node.parm("flux_kind")
    return p is not None and p.evalAsString() == "shot"

def _entity(node):
    """flux_<key> values of the kind shown; the other kind's slots are sent empty."""
    hidden = ("type", "name") if _is_shot(node) else ("ep", "seq", "shot")
    return {k: ("" if k in hidden else _pval(node, "flux_" + k)) for k in ENTITY_PARMS}

def _entity_key(node):
    return ":".join([_pval(node, "project")] + list(_entity(node).values()))

def menu_type(node):
    return _menu(list(_tokens(node).get("type") or []), "no project")

def menu_name(node):
    names = _tokens(node).get("name") or {}
    typ = _pval(node, "flux_type")
    return _menu(sorted(n for n, t in names.items() if not typ or t == typ), "no project")

def menu_ep(node):
    return ["", "(aucun)"] + _flat(list(_tokens(node).get("ep") or []))

def menu_seq(node):
    seqs = _tokens(node).get("seq") or {}
    ep = _pval(node, "flux_ep")
    return _menu(sorted(s for s, e in seqs.items() if not ep or (e or "") == ep), "no project")

def menu_shot(node):
    seq = _pval(node, "flux_seq")
    keys = (_tokens(node).get("shot") or {}).keys()
    return _menu(sorted(k.split("/", 1)[1] for k in keys if "/" in k and k.split("/", 1)[0] == seq), "no project")

def menu_step(node):
    return _menu(list(_tokens(node).get("step_shot" if _is_shot(node) else "step") or []), "no project")

def menu_task(node):
    tasks = (_tokens(node).get("tasks") or {}).get("shot" if _is_shot(node) else "asset") or {}
    return _menu(tasks.get(_pval(node, "flux_step")) or [], "choisis un step")

def menu_variant(node):
    project = _pval(node, "project")
    if not project:
        return _flat(["main"])
    variants = _cached("variants:" + _entity_key(node), _listed(
        "variants", [], "/dcc/houdini/importer/variants", project=project, **_entity(node)))
    return _menu(variants or ([] if _is_offline() else ["main"]), "main")

def menu_version(node):
    project = _pval(node, "project")
    if not project:
        return _flat(["live"])
    versions = _cached("versions:" + _entity_key(node), _listed(
        "versions", [], "/dcc/houdini/importer/versions", project=project, **_entity(node)))
    return _menu(versions or ([] if _is_offline() else ["live"]), "live")

def _sync_kind(node):
    """A node created with a seq (Open in, path_to_tokens) shows the shot fields."""
    p = node.parm("flux_kind")
    if p is not None and _pval(node, "flux_seq") and p.evalAsString() != "shot":
        p.set("shot")

def on_kind_change(node):
    """Asset <-> shot: steps differ, so step / task fall back to the first offered."""
    for name, menu in (("flux_step", menu_step), ("flux_task", menu_task)):
        p = node.parm(name)
        offered = menu(node)[::2]
        if _is_offline():                    # nothing listed: keep the choice of the artist
            break
        if p is not None and p.eval() not in offered:
            p.set(offered[0] if offered else "")
    resolve_path(node)


def _library(node):
    return _project_library(_pval(node, "project"))

def _project_library(project):
    if not project:
        return []
    def _fetch():
        r = _get("/dcc/houdini/importer/library", _timeout=_RESOLVE_TIMEOUT, project=project)
        return r.get("items", []), not r.get("_offline")
    return _cached("library:" + project, _fetch)

# Type (asset / decor / shot) -> Classe (assets) or Sequence (shots) -> Element
# (2026-09-19: one menu mixing everything was unreadable with many assets).
# lib_item keeps its "component:X" / "assembly:X" / "shot:SEQ/SHOT" key.

def _lib_kind(node):
    p = node.parm("lib_kind")
    return p.evalAsString() if p is not None else ""

def _lib_filtered(node):
    items = _library(node)
    kind = _lib_kind(node)
    if not kind:
        return items
    items = [i for i in items if i.get("kind") == kind]
    if kind == "asset" and _pval(node, "lib_type"):
        items = [i for i in items if i.get("type") == _pval(node, "lib_type")]
    if kind == "shot" and _pval(node, "lib_seq"):
        items = [i for i in items if i.get("seq") == _pval(node, "lib_seq")]
    return items

def menu_lib_type(node):
    types = sorted({i.get("type") for i in _library(node) if i.get("kind") == "asset" and i.get("type")})
    return ["", "Tous"] + _flat(types)

def menu_lib_seq(node):
    seqs = sorted({i.get("seq") for i in _library(node) if i.get("kind") == "shot" and i.get("seq")})
    return ["", "Toutes"] + _flat(seqs)

def menu_lib_item(node):
    items = _lib_filtered(node)
    if not items:
        return _menu([], "rien dans ce filtre" if _library(node) else "bibliotheque vide")
    # Nothing picked by default (2026-09-26): the artist chooses the element.
    out = ["", "(choisir un element)"]
    for it in sorted(items, key=lambda i: (i.get("seq", ""), i.get("name") or i["key"])):
        out += [it["key"], it.get("name") or it["label"]]
    return out

def on_lib_filter(node):
    """Type / Classe / Sequence changed: keep the element if it still matches, else
    none (never pick one for the artist)."""
    items = _lib_filtered(node)
    p = node.parm("lib_item")
    if p is not None and p.eval() not in [i["key"] for i in items] and not _is_offline():
        p.set("")
    resolve_path(node)

def menu_lib_version(node):
    key = _pval(node, "lib_item")
    it = next((i for i in _library(node) if i["key"] == key), None)
    return _menu(it["versions"] if it else [] if _is_offline() else ["live"], "live")

def _sync_lib_filters(node):
    """Kind / Type / Sequence follow the element (set by "Open in" or an old node).
    An empty Type / Sequence ("Tous") already shows the element: left as is."""
    key = _pval(node, "lib_item")
    it = next((i for i in _library(node) if i["key"] == key), None)
    if it is None:
        return
    p = node.parm("lib_kind")
    if p is not None and it.get("kind") and p.evalAsString() != it["kind"]:
        p.set(it["kind"])
    for name, field in (("lib_type", "type"), ("lib_seq", "seq")):
        p = node.parm(name)
        if p is not None and p.eval() and p.eval() != it.get(field, ""):
            p.set(it.get(field, ""))


# ── resolve ───────────────────────────────────────────────────────────────────

def _set_character(node, flag):
    p = node.parm("usd_character")
    if p is not None:
        p.set(1 if flag else 0)

def _is_lop(node):
    import hou
    try:
        return node.type().category() == hou.lopNodeTypeCategory()
    except Exception:
        return False

def _reload_lop(node):
    """Houdini keeps a USD file it already read: after a republish the stage would
    still show the old version. Reload the inner Reference LOP on every resolve."""
    for inner in ("reference", "sublayer"):
        ref = node.node(inner)
        btn = ref.parm("reload") if ref is not None else None
        if btn is not None:
            try:
                btn.pressButton()
            except Exception:
                pass

def _apply_lop(node, r):
    sub = node.parm("as_sublayer")
    if sub is not None:
        sub.set(1 if r.get("kind") == "shot" else 0)
    auto = node.parm("prim_auto")
    if r.get("prim_path") and (auto is None or auto.eval()):
        pp = node.parm("prim_path")
        if pp is not None:
            pp.set(r["prim_path"])
    _reload_lop(node)
    shot = r.get("kind") == "shot"
    _set_status(node, "OK  shot (sublayer)" if shot else "OK  " + _pval(node, "prim_path"))

def _reload_sop(node):
    """Same as the LOP: the import SOPs keep a file they already read, so a scene
    reopened after a republish would show the old LIVE (X4, ADR 0017)."""
    for inner in ("usd_import", "abc_import", "file_import", "char_import"):
        sop = node.node(inner)
        btn = sop.parm("reload") if sop is not None else None
        if btn is not None:
            try:
                btn.pressButton()
            except Exception:
                pass

def _apply(node, r):
    if r.get("_offline"):                    # never empty an import that works
        _set_status(node, "Import actuel garde : " + r["error"])
        return
    p = node.parm("resolved_path")
    if r.get("ok") and r.get("path"):
        if p: p.set(flux_scene_path(r["path"]))
        if _is_lop(node):
            _apply_lop(node, r)
            return
        _set_character(node, r.get("has_skel"))
        _reload_sop(node)
        ext = os.path.splitext(r["path"])[1]
        _set_status(node, f"OK  [{ext}]" + ("  character (skeleton)" if r.get("has_skel") else ""))
    else:
        if p: p.set("")
        _set_character(node, False)
        _set_status(node, r.get("error", "File not found"))

def resolve_path(node, opening=False):
    """Ask FLUX for the file of the choices. *opening* (scene load): a closed FLUX is not asked by every node."""
    if not opening:
        _ask_again()
    project = _pval(node, "project")
    _sm = node.parm("source_mode")
    mode = _sm.evalAsString() if _sm is not None else "tokens"
    if mode == "file":
        _apply(node, _get("/dcc/houdini/importer/probe", _timeout=_RESOLVE_TIMEOUT,
                          file=_pval(node, "free_path")))
        return
    if not project:
        _set_status(node, "No project selected"); return
    if mode == "library":
        if not _pval(node, "lib_item"):
            p = node.parm("resolved_path")
            if p: p.set("")
            _set_status(node, "Choisis un element de la bibliotheque")
            return
        _sync_lib_filters(node)
        _apply(node, _get("/dcc/houdini/importer/library_resolve", _timeout=_RESOLVE_TIMEOUT,
                          project=project,
                          key=_pval(node, "lib_item"), version=_pval(node, "lib_version") or "live"))
        return
    _sync_kind(node)
    _apply(node, _get(
        "/dcc/houdini/importer/resolve", _timeout=_RESOLVE_TIMEOUT,
        project=project, version=_pval(node, "flux_version") or "live", **_entity(node)))


# ── move to local ─────────────────────────────────────────────────────────────

def move_to_local(node):
    path = _pval(node, "resolved_path")
    if not path:
        _set_status(node, "Resolve a path first"); return
    r = _post("/dcc/houdini/import/move_to_local", {"file_path": path}, _timeout=_RESOLVE_TIMEOUT)
    if r.get("ok"):
        p = node.parm("resolved_path")
        if p: p.set(r["local_path"])
        _set_status(node, "Moved → " + r["local_path"])
    else:
        _set_status(node, "Move failed: " + r.get("error", "unknown"))


# ── use hub ───────────────────────────────────────────────────────────────────

def use_hub(node):
    _ask_again()
    r = _get("/dcc/houdini/importer/open_hub")
    _set_status(node, r["error"] if r.get("_offline") else "Opening FLUX Hub…")


# ── lifecycle ─────────────────────────────────────────────────────────────────

def _prefetch(node):
    """Warm the cache in a background thread so menus are instant on first open."""
    project = _pval(node, "project")
    def _work():
        _projects()
        if project:
            _project_tokens(project)
            _project_library(project)        # never the node: it can be deleted meanwhile
    threading.Thread(target=_work, daemon=True).start()

def on_created(node):
    _prefetch(node)

def on_loaded(node):
    import hou
    flux_set_job(hou.hipFile.path())
    resolve_path(node, opening=True)
    _prefetch(node)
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
_ptg.append(_only(_menu_str("lib_version", "Version",   "live", "menu_lib_version", "live follows new publishes, vNNN is frozen"), "library"))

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

# Resolve button — explicit re-resolve (useful after backend restart)
_btn_resolve = hou.ButtonParmTemplate(
    "btn_resolve", "↺  Resolve",
    script_callback="hou.phm().resolve_path(kwargs[\\'node\\'])",
    script_callback_language=_PY,
    help="Re-resolve the pipeline path from current tokens",
)
_ptg.append(_btn_resolve)

_ptg.append(hou.SeparatorParmTemplate("sep_options"))

# Move to local button
_ptg.append(hou.ButtonParmTemplate(
    "btn_move_local", "Move to Local  ($HIP/sourceimages/)",
    script_callback="hou.phm().move_to_local(kwargs[\\'node\\'])",
    script_callback_language=_PY,
    help="Copy the resolved file into the current Houdini project folder",
))

# Use Hub button
_ptg.append(hou.ButtonParmTemplate(
    "btn_use_hub", "Use the Hub",
    script_callback="hou.phm().use_hub(kwargs[\\'node\\'])",
    script_callback_language=hou.scriptLanguage.Python,
    help="Open or bring the FLUX Hub to the foreground",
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
