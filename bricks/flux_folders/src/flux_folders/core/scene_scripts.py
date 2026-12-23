"""The Python script hython runs to author the render scene of a sequence (ADR 0037): the maintainer's template +
FLUX Sequence + one render chain / FLUX Render / ROP per shot block (a plain string, tested without Houdini).

It saves ``dest_base`` + the extension of the licence (.hip, .hiplc, .hipnc) and assigns a JSON dict to `result`.
Machine paths never land in the scene (ADR 0012): $JOB and $POSE are cleared before the save.
"""

from __future__ import annotations

import json

from flux_folders.core.ports import JsonObject

# Token the HDA build scripts carry in place of the .hda path, replaced inside hython.
HDA_PATH_TOKEN = "__FLUX_HDA_PATH__"

# hou.session of the render scene: open on Solaris, network editor in /stage.
SESSION_SOURCE = """# FLUX: the render scene lives in /stage and /out, show /stage when it opens.
import hou


def _flux_show_stage():
    try:
        hou.ui.desktop("Solaris").setAsCurrent()
    except Exception:
        pass
    stage = hou.node("/stage")
    for pane in hou.ui.paneTabs():
        if stage is not None and pane.type() == hou.paneTabType.NetworkEditor:
            pane.setPwd(stage)


if hou.isUIAvailable():
    import hdefereval
    hdefereval.executeDeferred(_flux_show_stage)
"""


def render_scene_script(plan: JsonObject, dest_base: str) -> str:
    """Python run by hython: the maintainer's template + FLUX Sequence + one render chain / FLUX Render / ROP per
    shot block, saved as dest_base + licence ext."""
    return f"""
import hou, json, os, traceback
plan = json.loads({json.dumps(json.dumps(plan))})
result = {{"ok": False}}
try:
    def _outdated(t):
        nt = hou.nodeType(hou.lopNodeTypeCategory(), t)
        if nt is None:
            return True
        need = plan["required_parms"].get(t)
        return bool(need) and nt.parmTemplateGroup().find(need) is None
    missing = [t for t in plan["required"] if _outdated(t)]
    # Missing FLUX HDAs are built here into the user's otls (where the Shelf Manager
    # writes them): a sequence made before the rebuild still gets its scene.
    # Beside flux_shot.hda (installed by FLUX), else the Houdini prefs otls.
    _ref = hou.nodeType(hou.lopNodeTypeCategory(), "flux_shot")
    _lib = _ref.definition().libraryFilePath() if _ref is not None and _ref.definition() else ""
    _otls = (os.path.dirname(_lib) if _lib and os.path.isfile(_lib)
             else os.path.join(hou.homeHoudiniDirectory(), "otls")).replace(os.sep, "/")
    for _t in list(missing):
        try:
            os.makedirs(_otls, exist_ok=True)
            _g = {{}}
            exec(plan["builders"][_t].replace({HDA_PATH_TOKEN!r}, _otls + "/" + _t + ".hda"), _g)
            if not _outdated(_t):
                missing.remove(_t)
        except Exception:
            pass
    if missing:
        raise RuntimeError("HDA FLUX absents (%s) : reconstruis les HDA depuis le Shelf Manager"
                           % ", ".join(missing))
    hou.hipFile.load(plan["template"], suppress_save_prompt=True, ignore_load_warnings=True)
    # The range and the keys stay on their frames, only the rate changes.
    hou.setFps(plan["fps"], modify_frame_count=False, preserve_keyframes=True, preserve_frame_start=True)
    stage = hou.node("/stage")
    seq = plan["seq"]
    ns = {{}}
    exec(plan["sequence_module"], ns)
    # The template's ROPs carry its sequence: render_<template seq>_shotnnn. By prefix, a
    # plain replace would also hit the block number (render_001_shot001).
    out = hou.node("/out")
    old_prefix, new_prefix = "render_%s_" % plan["template_seq"], "render_%s_" % seq
    if out is not None and seq != plan["template_seq"]:
        for rop in out.children():
            if rop.name().startswith(old_prefix):
                rop.setName(new_prefix + rop.name()[len(old_prefix):], unique_name=True)
    # FLUX Sequence at the top of the tree, feeding STRUCTURE.
    top = stage.node("flux_sequence") or stage.createNode("flux_sequence", "flux_sequence")
    for name, value in (("project", plan["project"]), ("seq", seq), ("shot_count", plan["blocks"])):
        top.parm(name).set(value)
    structure = stage.node("STRUCTURE")
    if structure is not None and top.outputs():
        structure = None            # the template already wires it
    if structure is not None:
        if not structure.inputs():
            structure.setInput(0, top)
        top.setPosition(structure.position() + hou.Vector2(0, 1.5))
        # Into the innermost big box around STRUCTURE (SEQUENCE), not STRUCTURE's own.
        holders = [b for b in stage.networkBoxes()
                   if structure in b.items() and b.comment() != "STRUCTURE"]
        if holders:
            holder = min(holders, key=lambda b: len(b.items()))
            holder.addItem(top)
            for b in sorted(holders, key=lambda b: len(b.items())):
                ns["grow_box"](b)
    added, extra = ns["grow_to"](stage, plan["blocks"], plan["project"], seq)
    # Block n shows the n-th shot of the sequence: its imports (ENV = decors, CHAR =
    # characters) and its FLUX Render are filled, the artist can change them.
    real = [s["shot"] for s in plan["shots"]]
    for n in ns["shot_numbers"](stage):
        shot = real[n - 1] if n - 1 < len(real) else ""
        for prefix in ns["BLOCK_PARMS"]:
            node = stage.node(ns["block_node"](prefix, n))
            if node is None:
                continue
            for pname, pval in (("project", plan["project"]), ("seq", seq), ("shot", shot)):
                if node.parm(pname) is not None and (pval or pname != "shot"):
                    node.parm(pname).set(pval)
    top.parm("status_msg").set("%d shot(s)" % plan["blocks"])
    for rs in stage.children():
        if rs.type().name().startswith("karmarendersettings") and rs.parmTuple("resolution") is not None:
            if rs.parm("res_mode") is not None:
                rs.parm("res_mode").set("manual")
            for _p, _v in zip(rs.parmTuple("resolution"), plan["resolution"]):
                _p.lock(False)
                _p.deleteAllKeyframes()
                _p.set(_v)
    hou.setSessionModuleSource(plan["session"])
    for _var in ("JOB", "POSE"):
        hou.hscript("set -g %s = \'\'" % _var)
    _cat = hou.licenseCategory()
    _ext = ".hip" if _cat == hou.licenseCategoryType.Commercial \\
        else ".hiplc" if _cat == hou.licenseCategoryType.Indie else ".hipnc"
    _dest = {dest_base!r} + _ext
    os.makedirs(os.path.dirname(_dest), exist_ok=True)
    hou.hipFile.save(_dest)
    result = {{"ok": True, "path": _dest, "shots": ns["shot_numbers"](stage), "added": added}}
except Exception as exc:
    result = {{"ok": False, "error": "%s\\n%s" % (exc, traceback.format_exc())}}
"""
