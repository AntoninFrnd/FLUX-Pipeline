"""
FLUX Work: build the work template scenes (ADR 0051, ADR 0090: one work = one .hip).

Run with hython (licence needed, FLUX HDAs installed in the user prefs otls by the
Shelf Manager), never inside the FLUX backend:

    hython backend/dcc/houdini/work_template_build.py [out_dir]

Writes into *out_dir* (default ``backend/resources/scenes/houdini``):

* ``flux_template_sequence.hip``  the lighting base copied into every new project: one empty branch per kind
                      of element, a camera, a key light and the Karma render nodes;

and into its ``work`` folder:

* ``render.hip``      the maintainer's sequence render scene (``flux_template_sequence_render.hip``)
                      with a FLUX Work LOP in ``/stage``;
* ``default_sop.hip`` ``/obj/work`` geo: FLUX Work SOP, ``IN_ANIM`` -> ``OUT_WORK``;
* ``default_lop.hip`` ``/stage``: FLUX Work LOP and ``OUT_WORK``.

The FLUX Work context stays empty: FLUX copies a template into ``w000`` and the Work
fills it from the task's manifest when the scene opens. The extension of the outputs
is .hip (a Commercial licence); rerun when the render scene or the defaults change.
Houdini writes its save folder and its HDA folder into the scenes: put *out_dir* and
HOUDINI_USER_PREF_DIR in a neutral folder, then copy the results here.
Never load a .hipnc here: it turns the whole session non-commercial, and every file saved after it.
"""

# hou and pxr ship no type stubs
# pyright: reportMissingImports=false, reportMissingModuleSource=false, reportMissingTypeStubs=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# pyright: reportUnknownParameterType=false, reportUnknownLambdaType=false

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

HERE = os.path.dirname(os.path.abspath(__file__))
SCENES = os.path.normpath(os.path.join(HERE, "..", "..", "resources", "scenes", "houdini"))
RENDER_SOURCE = os.path.join(SCENES, "flux_template_sequence_render.hip")
SEQUENCE_BASE = "flux_template_sequence.hip"
WORK_NODE = "flux_work"

# Branches of the lighting base, in graft order: name, parent prim, prims taken from the branch.
BRANCHES = (
    ("env", "/asset/env", "/*"),
    ("char", "/asset/char", "/*"),
    ("fx", "/fx", "/*"),
    ("light_refs", "/light_refs", "/*"),
    ("cameras", "/cameras", "/cameras/*"),
    ("lights", "/lights", "/lights/*"),
)
LIGHT_REFS = ("grey_ball", "chrome_ball", "macbeth", "macbeth_flat")
BRANCH_SPACING = 4
BRANCH_OFFSET = 6
# Login and computer name Houdini stamps on every node.
NODE_AUTHOR = re.compile(rb"(?<=\n  author )\S+")

if TYPE_CHECKING:
    import hou


def _work_node(parent: hou.Node, category: str) -> hou.Node:
    import hou  # noqa: PLC0415 - only inside Houdini

    cat = hou.sopNodeTypeCategory() if category == "Sop" else hou.lopNodeTypeCategory()
    if hou.nodeType(cat, "flux_work") is None:
        raise RuntimeError(f"HDA flux_work ({category}) absente : installe les HDA FLUX (Shelf Manager)")
    for node in parent.children():
        if node.type().name() == "flux_work":
            return node
    return parent.createNode("flux_work", WORK_NODE)


def _note(parent: hou.Node, text: str, near: hou.Node) -> None:
    import hou  # noqa: PLC0415 - only inside Houdini

    note = parent.createStickyNote("flux_template_note")
    note.setText(text)
    note.setPosition(near.position() + hou.Vector2(3, 0))


def build_sequence_base(out_dir: str) -> dict[str, Any]:
    import hou  # noqa: PLC0415 - only inside Houdini

    hou.hipFile.clear(suppress_save_prompt=True)
    stage = hou.node("/stage")
    last = stage.createNode("primitive", "structure")
    last.parm("primpath").set("\n".join(["/asset", *(prim for _, prim, _ in BRANCHES)]))
    last.parm("primtype").set("UsdGeomScope")

    merges: dict[str, hou.Node] = {}
    for row, (name, prim, source) in enumerate(BRANCHES, start=1):
        merge = stage.createNode("merge", f"merge_{name}")
        merge.setPosition(hou.Vector2(BRANCH_OFFSET, 1 - row * BRANCH_SPACING))
        graft = stage.createNode("graftbranches", f"graft_{name}")
        graft.setPosition(hou.Vector2(0, -row * BRANCH_SPACING))
        graft.setInput(0, last)
        graft.setInput(1, merge)
        graft.parm("primpath").set(prim)
        graft.parm("parentprimtype").set("UsdGeomScope")
        graft.parm("srcprimpath1").set(source)
        graft.parm("dstprimpath1").set("")
        merges[name] = merge
        last = graft

    _feed(merges["cameras"], "camera", ["camera"])
    _feed(merges["lights"], "light::2.0", ["key"])
    _feed(merges["light_refs"], "reference::2.0", list(LIGHT_REFS))
    rop = _render_nodes(last)
    text = "Template FLUX : branche tes elements dans les merge_*, le rendu suit en bas."
    _note(stage, text, stage.node("structure"))
    return {**_save(os.path.join(out_dir, SEQUENCE_BASE)), "rop": rop.path()}


def _feed(merge: hou.Node, node_type: str, names: list[str]) -> None:
    import hou  # noqa: PLC0415 - only inside Houdini

    for index, name in enumerate(names):
        node = merge.parent().createNode(node_type, name)
        node.setPosition(merge.position() + hou.Vector2(index * 3, 1.5))
        merge.setInput(index, node)


def _render_nodes(last: hou.Node) -> hou.Node:
    """Karma settings, render pass and ROP below *last*."""
    import hou  # noqa: PLC0415 - only inside Houdini

    stage = last.parent()
    settings = stage.createNode("karmarendersettings", "render_settings")
    settings.parm("camera").set("/cameras/camera")
    render_pass = stage.createNode("renderpass", "render_pass")
    render_pass.parm("renderSource_control").set("set")
    render_pass.parm("renderSource").setExpression('chs("../render_settings/primpath")', hou.exprLanguage.Hscript)
    rop = stage.createNode("usdrender_rop", "render")
    rop.parm("renderpass").setExpression('chs("../render_pass/primpath")', hou.exprLanguage.Hscript)
    for node in (settings, render_pass, rop):
        node.setInput(0, last)
        node.setPosition(last.position() + hou.Vector2(0, -1.5))
        last = node
    render_pass.setDisplayFlag(True)
    return rop


def build_render(out_dir: str) -> dict[str, Any]:
    import hou  # noqa: PLC0415 - only inside Houdini

    hou.hipFile.load(RENDER_SOURCE, suppress_save_prompt=True, ignore_load_warnings=True)
    stage = hou.node("/stage")
    if stage is None:
        raise RuntimeError(f"/stage absent de {RENDER_SOURCE}")
    work = _work_node(stage, "Lop")
    top = min(
        (n.position() for n in stage.children() if n != work), key=lambda p: (-p[1], p[0]), default=hou.Vector2(0, 0)
    )
    work.setPosition(top + hou.Vector2(-4, 1.5))
    return _save(os.path.join(out_dir, "render.hip"))


def build_default_sop(out_dir: str) -> dict[str, Any]:
    import hou  # noqa: PLC0415 - only inside Houdini

    hou.hipFile.clear(suppress_save_prompt=True)
    geo = hou.node("/obj").createNode("geo", "work")
    for child in geo.children():
        child.destroy()
    work = _work_node(geo, "Sop")
    merge = geo.createNode("object_merge", "IN_ANIM")
    merge.parm("xformtype").set(1)  # into this object
    out = geo.createNode("null", "OUT_WORK")
    out.setInput(0, merge)
    out.setDisplayFlag(True)
    out.setRenderFlag(True)
    geo.layoutChildren()
    _note(geo, "Template FLUX : IN_ANIM = objet de l'anim du shot, travail entre IN et OUT.", work)
    return _save(os.path.join(out_dir, "default_sop.hip"))


def build_default_lop(out_dir: str) -> dict[str, Any]:
    import hou  # noqa: PLC0415 - only inside Houdini

    hou.hipFile.clear(suppress_save_prompt=True)
    stage = hou.node("/stage")
    work = _work_node(stage, "Lop")
    out = stage.createNode("null", "OUT_WORK")
    out.setDisplayFlag(True)
    stage.layoutChildren()
    _note(stage, "Template FLUX : pose un FLUX Shot Import en tete, travail jusqu'a OUT_WORK.", work)
    return _save(os.path.join(out_dir, "default_lop.hip"))


def _save(path: str) -> dict[str, Any]:
    import hou  # noqa: PLC0415 - only inside Houdini

    os.makedirs(os.path.dirname(path), exist_ok=True)
    for variable in ("JOB", "POSE"):
        hou.hscript(f"set -g {variable} = ''")
    hou.hipFile.save(path)
    _hide_authors(Path(path))
    works: list[str] = []
    for node in hou.node("/").allSubChildren():
        if node.type().name() == "flux_work":
            works.append(node.path())
    return {"out": path.replace("\\", "/"), "size": os.path.getsize(path), "flux_work": works}


def _hide_authors(scene: Path) -> None:
    """Houdini always writes the author. Same length, because a .hip is an archive that records entry sizes."""
    scene.write_bytes(NODE_AUTHOR.sub(_neutral_author, scene.read_bytes()))


def _neutral_author(author: re.Match[bytes]) -> bytes:
    size = len(author.group())
    return b"flux@".ljust(size, b"x")[:size]


def build(out_dir: str) -> dict[str, Any]:
    work_dir = os.path.join(out_dir, "work")
    return {
        "ok": True,
        "sequence_base": build_sequence_base(out_dir),
        "render": build_render(work_dir),
        "default_sop": build_default_sop(work_dir),
        "default_lop": build_default_lop(work_dir),
    }


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else SCENES
    print(json.dumps(build(target), indent=1))  # noqa: T201 - the Houdini console
