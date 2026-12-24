"""
FLUX - Houdini "FLUX Export" HDA: publish what is wired into it to FLUX (vNNN + live).

One node type name, three contexts (2026-09-25: "il doit pouvoir etre pose autant
dans le stage que obj ou autre") :
  * SOP (in a geo network)  : the input geometry, as bgeo.sc / abc / usd / obj / fbx;
  * LOP (in /stage)         : the input stage, as usd / usda / usdc;
  * OBJ (in /obj)           : the geo object picked in "Objet a exporter".
The node itself is a pass-through: it can sit anywhere in a chain.

"Publier" asks FLUX to publish (POST /dcc/houdini/exporter/export) from a background
thread, so Houdini's main thread stays free for the cook FLUX then drives through the
Houdini bridge (same path as the Publisher: dcc/houdini/houdini_export.publish_houdini_rop).
Before 2026-09-25 the backend served none of the /dcc/houdini/exporter/* routes this HDA
calls, so every node showed "FLUX offline" even with the bridge green.

The model, look or rig of an asset in a usd format is not written by that route: the node publishes it as the
Publisher does (POST /dcc/houdini/publish-usd), see dcc/houdini/houdini_publish_button.py. A new node fills its
entity from the name of the scene.

The publish target is an ADR 0097 entity, the same menus as FLUX Import: kind asset
(type + name) or shot ([ep] + seq + shot), then step / task / variant. FLUX builds the
file name (GET /dcc/houdini/exporter/filename), the HDA never assembles one.

The HDA holds a small bootstrap that fetches the real module from
GET /dcc/houdini/exporter/module, so a fix to MODULE_FUNCTIONS needs no HDA rebuild
(a parm change does).
"""

# hou and pxr ship no type stubs
# pyright: reportMissingImports=false, reportMissingModuleSource=false, reportMissingTypeStubs=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

from pathlib import Path
from typing import Any

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path
from flux_runtime.logs import get_logger

from dcc.houdini.client import houdini_client

log = get_logger(__name__)

NODE_NAME = "flux_exporter"
LABEL = "FLUX Export"

# Formats offered per context (the first one is the default).
FORMATS = {
    "Sop": ("bgeo.sc", "abc", "usd", "obj", "fbx"),
    "Object": ("bgeo.sc", "abc", "usd", "obj", "fbx"),
    "Lop": ("usd", "usda", "usdc"),
}

BOOTSTRAP: str = """
import json, os, urllib.request

def _flux_port():
    try:
        return int(os.environ.get("FLUX_PORT") or
                   open(os.path.join(os.environ.get("APPDATA",""), "FLUX", "backend_port")).read())
    except Exception:
        return 8765

def _load():
    with urllib.request.urlopen(f"http://127.0.0.1:{_flux_port()}/dcc/houdini/exporter/module", timeout=3) as _r:
        exec(json.loads(_r.read())["code"], globals())

try:
    _load()
except Exception:
    def _dead_menu(*a, **kw): return ["", "FLUX injoignable"]
    for _n in ("menu_project", "menu_type", "menu_name", "menu_ep", "menu_seq", "menu_shot",
               "menu_step", "menu_task", "menu_variant", "menu_format"):
        globals()[_n] = _dead_menu
    def export_geo(node):
        try:
            _load()
            globals()["export_geo"](node)
        except Exception:
            p = node.parm("status_msg")
            if p is not None:
                p.set("FLUX injoignable : demarre FLUX puis reessaie")
    def on_created(node): pass
    def on_loaded(node): pass
    def on_change(node): pass
    def on_kind_change(node): pass
"""

# Served by GET /dcc/houdini/exporter/module, exec()'d by the bootstrap (runs inside Houdini).
MODULE_FUNCTIONS: str = '''
import json, os, threading, time, urllib.error, urllib.parse, urllib.request

def _flux_port():
    try:
        return int(os.environ.get("FLUX_PORT") or
                   open(os.path.join(os.environ.get("APPDATA",""), "FLUX", "backend_port")).read())
    except Exception:
        return 8765

def _get(path, **params):
    url = f"http://127.0.0.1:{_flux_port()}" + path
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v})
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return json.loads(r.read())
    except Exception as exc:
        return {"ok": False, "error": str(exc), "_offline": True}

def _post(path, payload, timeout=900):
    req = urllib.request.Request(f"http://127.0.0.1:{_flux_port()}" + path,
                                 data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:
        try:
            return {"ok": False, "error": json.loads(exc.read()).get("detail", str(exc))}
        except Exception:
            return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": "FLUX injoignable (%s)" % exc}

_TTL = 30.0
_cache = {}

def _cached(key, fetch):
    """fetch() -> (data, ok). Only good answers are cached: an error is retried."""
    now = time.monotonic()
    if key in _cache and now < _cache[key][0]:
        return _cache[key][1]
    data, ok = fetch()
    if ok:
        _cache[key] = (now + _TTL, data)
    return data

def _pval(node, name):
    p = node.parm(name)
    return p.evalAsString() if p is not None else ""

def _status(node, msg):
    p = node.parm("status_msg")
    if p is not None:
        p.set(msg)

def _flat(items):
    out = []
    for i in items:
        out += [i, i]
    return out

def _context(node):
    return node.type().category().name()

def _projects():
    def fetch():
        r = _get("/dcc/houdini/exporter/tokens")
        return r.get("projects", []), not r.get("_offline")
    return _cached("projects", fetch)

def _tokens(node):
    return _project_tokens(_pval(node, "project"))

def _project_tokens(project):
    if not project:
        return {}
    def fetch():
        r = _get("/dcc/houdini/exporter/tokens", project=project)
        return r.get("tokens", {}), not r.get("_offline")
    return _cached("tokens:" + project, fetch)

def menu_project(node):
    p = _projects()
    return _flat(p) if p else ["", "FLUX injoignable ou aucun projet"]

# ADR 0097 entity, same menus as FLUX Import.
ENTITY_PARMS = ("type", "name", "ep", "seq", "shot", "step", "task", "variant")

def _is_shot(node):
    p = node.parm("flux_kind")
    return p is not None and p.evalAsString() == "shot"

def _entity(node):
    """flux_<key> values of the kind shown; the other kind's slots are sent empty."""
    hidden = ("type", "name") if _is_shot(node) else ("ep", "seq", "shot")
    return {k: ("" if k in hidden else _pval(node, "flux_" + k)) for k in ENTITY_PARMS}

def _or_empty(keys, empty="choisis un projet"):
    return _flat(keys) if keys else ["", empty]

def menu_type(node):
    return _or_empty(list(_tokens(node).get("type") or []))

def menu_name(node):
    names = _tokens(node).get("name") or {}
    typ = _pval(node, "flux_type")
    return _or_empty(sorted(n for n, t in names.items() if not typ or t == typ))

def menu_ep(node):
    return ["", "(aucun)"] + _flat(list(_tokens(node).get("ep") or []))

def menu_seq(node):
    seqs = _tokens(node).get("seq") or {}
    ep = _pval(node, "flux_ep")
    return _or_empty(sorted(q for q, e in seqs.items() if not ep or (e or "") == ep))

def menu_shot(node):
    seq = _pval(node, "flux_seq")
    keys = (_tokens(node).get("shot") or {}).keys()
    return _or_empty(sorted(k.split("/", 1)[1] for k in keys if "/" in k and k.split("/", 1)[0] == seq))

def menu_step(node):
    return _or_empty(list(_tokens(node).get("step_shot" if _is_shot(node) else "step") or []))

def menu_task(node):
    tasks = (_tokens(node).get("tasks") or {}).get("shot" if _is_shot(node) else "asset") or {}
    return _or_empty(tasks.get(_pval(node, "flux_step")) or [], "choisis un step")

def menu_variant(node):
    """main first, then the variants already published (a new one can be typed)."""
    project = _pval(node, "project")
    query = {k: v for k, v in _entity(node).items() if k != "variant"}
    def fetch():
        r = _get("/dcc/houdini/importer/variants", project=project, **query)
        return r.get("variants") or [], not r.get("_offline")
    found = _cached("variants:" + ":".join([project] + list(query.values())), fetch) if project else []
    return _flat(["main"] + [v for v in found if v != "main"])

_FORMATS = __FORMATS__

def menu_format(node):
    return _flat(_FORMATS.get(_context(node), _FORMATS["Sop"]))

def _base(node):
    """Publish base name built by FLUX ("" + the reason when a slot is missing)."""
    project = _pval(node, "project")
    if not project:
        return "", "Choisis un projet"
    r = _get("/dcc/houdini/exporter/filename", project=project, **_entity(node))
    if r.get("_offline"):
        return "", "FLUX injoignable : demarre FLUX puis reessaie"
    return r.get("base") or "", r.get("error") or ""

def on_change(node):
    base, why = _base(node)
    fmt = _pval(node, "flux_format")
    p = node.parm("preview")
    if p is not None:
        usd = _usd()
        ext = "usd" if base and usd and usd.department_of(node) else fmt
        p.set((base + "_vNNN." + ext) if base else why)

def on_kind_change(node):
    """Asset <-> shot: steps differ, so step / task fall back to the first offered."""
    for name, menu in (("flux_step", menu_step), ("flux_task", menu_task)):
        p = node.parm(name)
        offered = menu(node)[::2]
        if p is not None and p.eval() not in offered:
            p.set(offered[0] if offered else "")
    on_change(node)

def _source(node):
    """What FLUX exports: this node (SOP / LOP, a pass-through) or the picked object."""
    if _context(node) != "Object":
        return node.path()
    target = node.parm("source_obj").evalAsNode() if node.parm("source_obj") else None
    return target.path() if target is not None else ""

_busy = set()

def _usd():
    """The USD publish of an asset lives in the FLUX backend: None on a machine without it."""
    import importlib, sys
    if __BACKEND__ not in sys.path:
        sys.path.insert(0, __BACKEND__)
    try:
        return importlib.import_module("dcc.houdini.houdini_publish_button")
    except ImportError:
        return None

def export_geo(node):
    usd = _usd()
    if usd is None:
        _status(node, "Il faut FLUX sur ce poste pour publier."); return
    department = usd.department_of(node)
    if department:
        usd.publish(node, department)
        return
    project = _pval(node, "project")
    fmt = _pval(node, "flux_format")
    base, why = _base(node)
    if not base:
        _status(node, why or "Entite incomplete"); return
    src = _source(node)
    if not src:
        _status(node, "Choisis l'objet a exporter"); return
    if node.path() in _busy:
        _status(node, "Publication deja en cours"); return
    payload = {
        "project": project, **_entity(node), "format": fmt, "source_path": src,
        "description": _pval(node, "description"),
    }
    try:
        # Several Houdini can run: FLUX must cook in this one.
        import sys
        payload["houdini_port"] = sys.modules["flux_houdini_server"]._httpd.server_address[1]
    except Exception:
        pass
    if node.parm("anim") is not None and node.evalParm("anim"):
        payload["frame_range"] = [int(node.evalParm("frange1")), int(node.evalParm("frange2")), 1]
    _busy.add(node.path())
    _status(node, "Publication en cours...")
    path = node.path()

    def _work():
        r = _post("/dcc/houdini/exporter/export", payload)
        if r.get("ok"):
            msg = "Publie %s -> %s" % (r.get("version_str") or "", r.get("path") or "")
        else:
            msg = "Publication echouee : %s" % (r.get("error") or r.get("detail") or "?")
        def _done():
            _busy.discard(path)
            n = hou.node(path)
            if n is not None:
                _status(n, msg)
        try:
            import hdefereval
            hdefereval.executeDeferred(_done)
        except Exception:
            _done()
    # The cook runs on Houdini's main thread, driven by FLUX through the bridge: this
    # callback must return first, or both sides wait on each other.
    threading.Thread(target=_work, daemon=True).start()

def _prefetch(node):
    project = _pval(node, "project")         # read here: the node can be deleted before the thread runs
    def _work():
        _projects()
        _project_tokens(project)
    threading.Thread(target=_work, daemon=True).start()

def on_created(node):
    fmts = _FORMATS.get(_context(node), _FORMATS["Sop"])
    if _pval(node, "flux_format") not in fmts:
        node.parm("flux_format").set(fmts[0])
    usd = _usd()
    if usd:
        usd.fill_from_scene(node)
    on_change(node)
    _prefetch(node)

def on_loaded(node):
    _prefetch(node)
'''.replace("__FORMATS__", repr(FORMATS)).replace("__BACKEND__", repr(str(Path(__file__).resolve().parents[3])))


# Where the build container lives, per context.
_CONTAINERS = {
    "Sop": (
        "hou.sopNodeTypeCategory()",
        '_obj = hou.node("/obj")\n'
        '_old = _obj.node("__flux_exporter_build__")\n'
        "if _old is not None:\n"
        "    _old.destroy()\n"
        '_box = _obj.createNode("geo", "__flux_exporter_build__")\n'
        "_box.deleteItems(_box.children())\n"
        '_sub = _box.createNode("subnet", "flux_exporter")\n'
        '_passthrough = _sub.createNode("null", "OUT")\n'
        "_passthrough.setInput(0, _sub.indirectInputs()[0])\n"
        "_passthrough.setDisplayFlag(True)\n"
        "_passthrough.setRenderFlag(True)\n"
        "_n_in = 1\n",
    ),
    "Lop": (
        "hou.lopNodeTypeCategory()",
        '_stage = hou.node("/stage") or hou.node("/").createNode("lopnet", "stage")\n'
        '_old = _stage.node("__flux_exporter_build__")\n'
        "if _old is not None:\n"
        "    _old.destroy()\n"
        '_sub = _stage.createNode("subnet", "__flux_exporter_build__")\n'
        "_box = _sub\n"
        "for _c in _sub.children():\n"
        '    if _c.type().name() != "output":\n'
        "        _c.destroy()\n"
        '_o = next((c for c in _sub.children() if c.type().name() == "output"), None) \\\n'
        '    or _sub.createNode("output", "output0")\n'
        "_o.setInput(0, _sub.indirectInputs()[0])\n"
        "_n_in = 1\n",
    ),
    "Object": (
        "hou.objNodeTypeCategory()",
        '_obj = hou.node("/obj")\n'
        '_old = _obj.node("__flux_exporter_build__")\n'
        "if _old is not None:\n"
        "    _old.destroy()\n"
        '_sub = _obj.createNode("subnet", "__flux_exporter_build__")\n'
        "_box = _sub\n"
        "_sub.deleteItems(_sub.children())\n"
        "_n_in = 0\n",
    ),
}


def _build_code(hda_path: str, context: str) -> str:
    from dcc.houdini.hda.hda_common import FINALIZE as _finalize  # noqa: PLC0415, N811 - loaded when used
    from dcc.houdini.hda.hda_common import ICON_PATH as icon_path  # noqa: PLC0415, N811 - loaded when used
    from dcc.houdini.hda.preserve_instances import RESTORE, snapshot  # noqa: PLC0415 - loaded when used

    category, container = _CONTAINERS[context]
    _snapshot = snapshot(category, NODE_NAME).replace("{{", "{").replace("}}", "}")
    formats = FORMATS[context]
    # /obj: nothing is wired in, the node publishes the geo object picked here.
    source_parm = (
        (
            '_src = hou.StringParmTemplate("source_obj", "Objet a exporter", 1, default_value=("",),\n'
            "                              string_type=hou.stringParmType.NodeReference,\n"
            '                              help="Objet geo publie (son node de rendu)")\n'
            '_src.setTags({"opfilter": "!!OBJ!!", "oprelative": "."})\n'
            "_ptg.append(_src)\n"
        )
        if context == "Object"
        else ""
    )
    cleanup = "_box.destroy()\n" if context == "Sop" else ""

    return f"""
import hou
{_snapshot}

_HDA_PATH = {hda_path!r}
_ICON_PATH = {icon_path!r}
_NAME = {NODE_NAME!r}
_PY = hou.scriptLanguage.Python
_PM_CODE = {BOOTSTRAP!r}
_CB = "hou.phm().on_change(kwargs['node'])"

def _menu(name, label, default, fn, help_txt):
    t = hou.StringParmTemplate(name, label, 1, default_value=(default,), help=help_txt)
    t.setItemGeneratorScript("hou.phm()." + fn + "(kwargs['node'])")
    t.setItemGeneratorScriptLanguage(_PY)
    t.setScriptCallback(_CB)
    t.setScriptCallbackLanguage(_PY)
    return t

_ptg = hou.ParmTemplateGroup()
_ptg.append(_menu("project", "Projet", "", "menu_project", "Projet FLUX"))
_ptg.append(hou.MenuParmTemplate(
    "flux_kind", "Entite", ("asset", "shot"), menu_labels=("Asset", "Shot"), default_value=0,
    script_callback="hou.phm().on_kind_change(kwargs['node'])",
    script_callback_language=_PY, help="Asset (type + name) or shot ([ep] + seq + shot)"))

def _kind_only(t, kind):
    t.setConditional(hou.parmCondType.HideWhen, "{{ flux_kind != " + kind + " }}")
    return t

_ptg.append(_kind_only(_menu("flux_type", "Type", "", "menu_type", "Asset type (char, prop, set...)"), "asset"))
_ptg.append(_kind_only(_menu("flux_name", "Nom", "", "menu_name", "Asset name of that type"), "asset"))
_ptg.append(_kind_only(_menu("flux_ep", "Episode", "", "menu_ep", "Episode (empty when the project has none)"), "shot"))
_ptg.append(_kind_only(_menu("flux_seq", "Sequence", "", "menu_seq", "Sequence number (010)"), "shot"))
_ptg.append(_kind_only(_menu("flux_shot", "Shot", "", "menu_shot", "Shot number of the sequence (0010)"), "shot"))
_ptg.append(_menu("flux_step", "Step", "", "menu_step", "Step published (modeling, rig, anim...)"))
_ptg.append(_menu("flux_task", "Task", "", "menu_task", "Task of the step"))
_ptg.append(_menu("flux_variant", "Variant", "main", "menu_variant", "Variant folder (main, or a new one typed here)"))
_ptg.append(_menu("flux_format", "Format", {formats[0]!r}, "menu_format", "Format du fichier publie"))
{source_parm}_ptg.append(hou.SeparatorParmTemplate("sep_anim"))
_anim = hou.ToggleParmTemplate("anim", "Animation", default_value=False,
                               help="Un seul fichier anime sur la plage (abc, usd)")
_ptg.append(_anim)
_fr = hou.IntParmTemplate("frange", "Plage", 2, default_value=(1001, 1100),
                          default_expression=("$FSTART", "$FEND"),
                          default_expression_language=(hou.scriptLanguage.Hscript,
                                                       hou.scriptLanguage.Hscript))
_fr.setConditional(hou.parmCondType.DisableWhen, "{{ anim == 0 }}")
_ptg.append(_fr)
_ptg.append(hou.StringParmTemplate("description", "Commentaire", 1, default_value=("",)))
_ptg.append(hou.SeparatorParmTemplate("sep_action"))
_prev = hou.StringParmTemplate("preview", "Fichier", 1, default_value=("",),
                               help="Nom du fichier publie (la version est choisie par FLUX)")
_ptg.append(_prev)
_ptg.append(hou.ButtonParmTemplate("btn_export", "Publier dans FLUX",
                                   script_callback="hou.phm().export_geo(kwargs['node'])",
                                   script_callback_language=_PY,
                                   help="Publie une nouvelle version (vNNN) et met a jour live"))
_ptg.append(hou.StringParmTemplate("status_msg", "Statut", 1, default_value=("",)))

{container}
_sub.layoutChildren()

_asset = _sub.createDigitalAsset(name=_NAME, hda_file_name=_HDA_PATH, description={LABEL!r},
                                 min_num_inputs=_n_in, max_num_inputs=_n_in, version="1.0")
{_finalize}
{cleanup}{RESTORE}
result = {{"ok": True, "path": _HDA_PATH, "node_type": {context!r} + "/" + _NAME}}
"""


def _build(hda_path: str, context: str) -> dict[str, Any]:
    log.info("Building FLUX Export HDA (%s) -> %s", context, hda_path)
    resp = houdini_client.run(_build_code(hda_path, context))
    if resp.get("ok"):
        log.info("FLUX Export HDA built (%s): %s", context, hda_path)
    else:
        log.error("FLUX Export HDA build failed (%s): %s", context, resp.get("error"))
    return resp


def build_hda(hda_path: str) -> dict[str, Any]:
    """SOP FLUX Export (in a geo network)."""
    return _build(hda_path, "Sop")


def build_hda_lop(hda_path: str) -> dict[str, Any]:
    """LOP FLUX Export (in /stage)."""
    return _build(hda_path, "Lop")


def build_hda_obj(hda_path: str) -> dict[str, Any]:
    """Object-level FLUX Export (in /obj), exports the picked geo object."""
    return _build(hda_path, "Object")
