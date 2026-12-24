"""
FLUX - Houdini "FLUX Render Submit" LOP HDA: send a shot to the Tractor farm (ADR 0015).

No farm logic here: the node only calls POST /render/submit, the same route as the
Tractor page of the launcher (freeze LIVE -> vNNN, Tractor job, team settings).

  * the shot (project / sequence / shot, frame range) comes from the FLUX Shot Import
    found upstream;
  * Source "Shot publie": the backend freezes and renders the published shot stage;
  * Source "Entree LOP": the input stage is written with a USD ROP to
    <shot>/render/_stages/<SEQ>_<SHOT>_<date>.usd (never overwritten), then rendered.

The HDA holds its whole module: without FLUX the input passes through, only the buttons need FLUX.
"""

# hou and pxr ship no type stubs
# pyright: reportMissingImports=false, reportMissingModuleSource=false, reportMissingTypeStubs=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false

# ruff: noqa: E501  lines of the code sent to Houdini stay as they are

from __future__ import annotations

from typing import Any

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path
from flux_runtime.logs import get_logger

from dcc.houdini.client import houdini_client
from dcc.houdini.hda.hda_common import MODULE_BASE

log = get_logger(__name__)

NODE_NAME = "flux_render_submit"
LABEL = "FLUX Render Submit"

# PythonModule of the HDA (runs inside Houdini).
MODULE_FUNCTIONS: str = (
    MODULE_BASE
    + '''
import datetime
import hou

SHOT_TYPE = "flux_shot"

def _pval(node, name):
    p = node.parm(name)
    return p.evalAsString() if p is not None else ""

def _set(node, name, value):
    p = node.parm(name)
    if p is not None:
        p.set(value)

def _status(node, msg):
    _set(node, "status_msg", msg)

def _upstream_shot(node):
    seen, todo = set(), [node]
    while todo:
        cur = todo.pop(0)
        if cur is None or cur.path() in seen:
            continue
        seen.add(cur.path())
        if cur is not node and cur.type().name().split("::")[0] == SHOT_TYPE:
            return cur
        ins = list(cur.inputs())
        if cur.type().name().split("::")[0] == "switch" and ins:
            try:
                ins = [ins[int(cur.evalParm("input"))]]
            except Exception:
                ins = ins[:1]
        todo.extend(i for i in ins if i is not None)
    return None

def _shot_node(node):
    path = _pval(node, "shot_node")
    n = hou.node(path) if path else None
    return n if n is not None else _upstream_shot(node)

def sync_shot(node):
    shot = _shot_node(node)
    if shot is None:
        _status(node, "Pas de FLUX Shot Import en amont : branche-en un ou remplis Shot Node")
        return None
    if not _pval(node, "shot_node"):
        _set(node, "shot_node", node.relativePathTo(shot))
    for name in ("project", "seq", "shot"):
        p = node.parm(name)
        if p is not None and shot.parm(name) is not None:
            p.setExpression('chs(chsop("shot_node") + "/%s")' % name, hou.exprLanguage.Hscript)
    for comp in ("x", "y"):
        p = node.parm("frame_range" + comp)
        if p is not None and shot.parm("frame_range" + comp) is not None:
            p.setExpression('ch(chsop("shot_node") + "/frame_range%s")' % comp, hou.exprLanguage.Hscript)
    _status(node, "Shot : %s %s" % (_pval(node, "seq"), _pval(node, "shot")))
    return shot

def _project_folder(node):
    """The folder of the project to render: the one of the shot file, of $JOB, or of the scene."""
    project = _pval(node, "project")
    shot = _shot_node(node)
    shot_file = _pval(shot, "resolved_path") if shot is not None else ""
    for path in (shot_file, "$JOB/scene", hou.hipFile.path()):
        root = flux_project_root(path) if path else ""
        if os.path.basename(root).lower() == project.lower():
            return root
    raise RuntimeError("dossier du projet %s introuvable depuis cette scene" % project)

def _shot_folder(node, seq, shot):
    """The folder of the shot: the one that holds its assembled file, else the usual place."""
    project = _project_folder(node)
    shot_node = _shot_node(node)
    shot_file = _pval(shot_node, "resolved_path") if shot_node is not None else ""
    folder = os.path.dirname(os.path.dirname(hou.text.expandString(shot_file))).replace("\\\\", "/")
    if folder.startswith(project + "/") and folder.endswith("/%s" % shot):
        return folder
    return "%s/shots/%s/%s" % (project, seq, shot)

def _write_input_stage(node):
    """The input stage as a new file of the shot (ADR 0055 layout), never overwritten."""
    src = node.inputs()[0] if node.inputs() else None
    if src is None:
        raise RuntimeError("Rien n'est branche en entree")
    seq, shot = _pval(node, "seq"), _pval(node, "shot")
    folder = "%s/render/_stages" % _shot_folder(node, seq, shot)
    # Asked before writing: without FLUX the file would stay there for nothing.
    _ask_again()
    if _get("/health").get("_offline"):
        raise RuntimeError("FLUX est ferme, ouvre-le puis renvoie")
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, "%s_%s_%s.usd" % (seq, shot, datetime.datetime.now().strftime("%Y%m%d_%H%M%S")))
    rop = node.parent().createNode("usd_rop", "__flux_render_submit_export__")
    try:
        rop.parm("loppath").set(src.path())
        rop.parm("lopoutput").set(out)
        for name, value in (("striplayerbreaks", 1), ("savestyle", "flattenimplicitlayers"), ("trange", 0)):
            p = rop.parm(name)
            if p is not None:
                p.set(value)
        rop.parm("execute").pressButton()
        errors = rop.errors()
        if errors:
            raise RuntimeError("; ".join(errors))
    finally:
        rop.destroy()
    return out.replace("\\\\", "/")

def submit(node):
    if not _pval(node, "seq") or not _pval(node, "shot"):
        sync_shot(node)
    project, seq, shot = _pval(node, "project"), _pval(node, "seq"), _pval(node, "shot")
    if not (project and seq and shot):
        _status(node, "Shot inconnu : branche un FLUX Shot Import en amont")
        return
    body = {"project": project, "seq": seq, "shot": shot,
            "frame_start": node.evalParm("frame_rangex"), "frame_end": node.evalParm("frame_rangey"),
            "renderer": _pval(node, "renderer") or "karma", "freeze": bool(node.evalParm("freeze"))}
    if _pval(node, "source") == "input":
        _status(node, "Ecriture du stage d'entree...")
        try:
            body["usd_path"] = _write_input_stage(node)
        except Exception as exc:
            _status(node, "Ecriture du stage echouee : %s" % exc)
            return
    _status(node, "Envoi a la farm...")
    resp = _post("/render/submit", body, _timeout=300)
    if resp.get("ok") is False:
        _status(node, "Envoi echoue : %s" % resp.get("error"))
        return
    warn = " (%d avertissement(s), voir l'onglet Tractor de FLUX)" % len(resp["warnings"]) if resp.get("warnings") else ""
    if resp.get("dry_run"):
        _status(node, "Simulation : job ecrit dans %s, rien n'est envoye%s" % (resp.get("output"), warn))
    else:
        _status(node, "Job %s envoye : %s%s" % (resp.get("jid"), resp.get("title"), warn))

def on_created(node):
    try:
        sync_shot(node)
    except Exception:
        pass

def on_loaded(node):
    pass
'''
)


def _build_code(hda_path: str) -> str:
    from dcc.houdini.hda.hda_common import FINALIZE as _finalize  # noqa: PLC0415, N811 - loaded when used
    from dcc.houdini.hda.hda_common import icon_file  # noqa: PLC0415 - loaded when used

    icon_path = icon_file("render")
    from dcc.houdini.hda.preserve_instances import RESTORE, snapshot  # noqa: PLC0415 - loaded when used

    _snapshot = snapshot("hou.lopNodeTypeCategory()", NODE_NAME).replace("{{", "{").replace("}}", "}")
    return f"""
import hou
{_snapshot}

_HDA_PATH = {hda_path!r}
_ICON_PATH = {icon_path!r}
_NAME = {NODE_NAME!r}
_PY = hou.scriptLanguage.Python
_PM_CODE = {MODULE_FUNCTIONS!r}

def _btn(name, label, fn, help_txt=""):
    return hou.ButtonParmTemplate(name, label, script_callback="hou.phm().%s(kwargs['node'])" % fn,
                                  script_callback_language=_PY, help=help_txt)

_ptg = hou.ParmTemplateGroup()
_ptg.append(hou.StringParmTemplate("shot_node", "Shot Node", 1, default_value=("",),
                                   string_type=hou.stringParmType.NodeReference,
                                   help="FLUX Shot Import of this branch (empty = found upstream)"))
_ptg.append(_btn("btn_sync", "Relire le shot", "sync_shot", "Find the FLUX Shot Import upstream again"))
for _n, _l in (("project", "Projet"), ("seq", "Sequence"), ("shot", "Shot")):
    _t = hou.StringParmTemplate(_n, _l, 1, default_value=("",))
    _t.setConditional(hou.parmCondType.DisableWhen, '{{ shot_node != "" }}')
    _ptg.append(_t)
_ptg.append(hou.IntParmTemplate("frame_range", "Plage", 2, default_value=(1, 0)))
_ptg.append(hou.SeparatorParmTemplate("sep_farm"))
_ptg.append(hou.MenuParmTemplate("source", "Source", ("shot", "input"), ("Shot publie", "Entree LOP"),
                                 default_value=0,
                                 help="Shot publie: the published shot stage. Entree LOP: this node's input, written as a new file of the shot"))
_ptg.append(hou.MenuParmTemplate("renderer", "Moteur", ("karma", "renderman"), ("Karma", "RenderMan"),
                                 default_value=0))
_ptg.append(hou.ToggleParmTemplate("freeze", "Geler la version", default_value=True,
                                   help="Render frozen vNNN files, not LIVE (a LIVE can move during the render)"))
_ptg.append(_btn("btn_submit", "Envoyer sur la farm", "submit", "Send this shot to Tractor through FLUX"))
_ptg.append(hou.StringParmTemplate("status_msg", "Statut", 1, default_value=("",)))

_stage = hou.node("/stage") or hou.node("/").createNode("lopnet", "stage")
_old = _stage.node("__flux_render_submit_build__")
if _old is not None:
    _old.destroy()
_sub = _stage.createNode("subnet", "__flux_render_submit_build__")
for _c in _sub.children():
    if _c.type().name() != "output":
        _c.destroy()
_out = next((c for c in _sub.children() if c.type().name() == "output"), None) \\
    or _sub.createNode("output", "output0")
_out.setInput(0, _sub.indirectInputs()[0])
_sub.layoutChildren()

_asset = _sub.createDigitalAsset(name=_NAME, hda_file_name=_HDA_PATH, description={LABEL!r},
                                 min_num_inputs=1, max_num_inputs=1, version="1.0")
{_finalize}
{RESTORE}
result = {{"ok": True, "path": _HDA_PATH, "node_type": "Lop/" + _NAME}}
"""


def build_hda(hda_path: str) -> dict[str, Any]:
    """Build the FLUX Render Submit LOP HDA in the running Houdini."""
    log.info("Building FLUX Render Submit HDA -> %s", hda_path)
    resp = houdini_client.run(_build_code(hda_path))
    if resp.get("ok"):
        log.info("FLUX Render Submit HDA built: %s", hda_path)
    else:
        log.error("FLUX Render Submit HDA build failed: %s", resp.get("error"))
    return resp
