"""HoudiniInstance and the hou* nodes (02_NODES §8.2).

Every node talks to Houdini through the session's run(code): the live server or the hython
worker, same code, which assigns ``result``. Export, cook and import reuse dcc/houdini with the
session as client. A dcc_node value is a node path. houPublish is in dcc_publish.py.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from dcc import api as dcc_api

from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.contract import NodeContext, NodeError, Values
from flux_flows.nodes.registry import flow_node, port

SOFT = "houdini"
_S = dc.session_port(SOFT, "Houdini")
_NODE = port("node", "dcc_node", "Node Houdini (chemin)", "Houdini node (path)", "/obj/geo1/OUT")
_NODE_REQ = port("node", "dcc_node", "Node Houdini (chemin)", "Houdini node (path)", "/obj/geo1/OUT", required=True)
SCENE_EXTS = (".hip", ".hiplc", ".hipnc")

dc.instance_node(SOFT, icon="Flame", shelf=170)


def _resp(resp: dict[str, Any], what: str) -> dict[str, Any]:
    if not resp.get("ok"):
        raise NodeError(f"{what} : {resp.get('error') or 'echec'}")
    return resp.get("result") or {}


# -- scenes ------------------------------------------------------------------------------


@flow_node(
    "dcc.hou_open_scene",
    "houOpenScene",
    icon="FolderOpen",
    inputs=[
        dc.EXEC,
        _S,
        port("path", "path", "Scène à ouvrir (.hip)", "Scene to open (.hip)", "$FLUX/PROJ/shot010_fx_v003.hip"),
    ],
    outputs=[dc.THEN, dc.ERR, port("scene", "path", "Scène ouverte", "Opened scene")],
    params=[dc.flag("new", "Scène vide (ignore path)", "Empty scene (path ignored)"), dc.DISCARD],
    session="houdini",
    effect=True,
    destructive=dc.IF_DISCARD,
    simulate=dc.sim(
        lambda i, p: "viderait la scène" if p.get("new") else f"ouvrirait {i.get('path')}",
        lambda i, p: {"scene": str(i.get("path") or "")},
        "path",
    ),
    shelf=171,
    aliases=["ouvrir", "open", "load", "hip"],
    doc_fr="Ouvre une scène dans Houdini (ou une scène vide). Refuse si la scène courante a des "
    "modifications non enregistrées, sauf discard_changes.",
    doc_en="Opens a scene in Houdini (or an empty one). Refused when the current scene has unsaved "
    "changes, unless discard_changes.",
)
def hou_open_scene(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    new = bool(params.get("new"))
    path = "" if new else dc.path_input(ctx, inputs.get("path"), "path")
    code = (
        f"_discard = {bool(params.get('discard_changes'))!r}\n"
        "if hou.hipFile.hasUnsavedChanges() and not _discard:\n"
        "    raise RuntimeError('scene modifiee non enregistree : enregistre-la ou coche discard_changes')\n"
        + (
            "hou.hipFile.clear(suppress_save_prompt=True)\n"
            if new
            else f"hou.hipFile.load({path!r}, suppress_save_prompt=True, ignore_load_warnings=True)\n"
        )
        + "result = hou.hipFile.path()\n"
    )
    return {"scene": str(dc.call(s, code))}


@flow_node(
    "dcc.hou_save_scene",
    "houSaveScene",
    icon="Save",
    inputs=[
        dc.EXEC,
        _S,
        port(
            "path",
            "path",
            "Vide = en place ; sinon enregistre sous ce nom",
            "Empty = in place; else saved under this name",
            "",
        ),
    ],
    outputs=[dc.THEN, dc.ERR, port("path", "path", "Scène enregistrée", "Saved scene")],
    params=[dc.OVERWRITE],
    session="houdini",
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=dc.sim(
        lambda i, p: "sauverait la scène" + (f" sous {i.get('path')}" if i.get("path") else " en place"),
        lambda i, p: {"path": str(i.get("path") or "")},
        "path",
    ),
    shelf=172,
    aliases=["enregistrer", "save", "sauver"],
    doc_fr="Enregistre la scène Houdini en place, ou sous un autre nom (.hip, .hiplc, .hipnc).",
    doc_en="Saves the Houdini scene in place, or under another name (.hip, .hiplc, .hipnc).",
)
def hou_save_scene(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    if inputs.get("path") in (None, ""):
        return {"path": str(dc.call(s, "hou.hipFile.save()\nresult = hou.hipFile.path()\n"))}
    path = dc.path_input(ctx, inputs.get("path"), "path")
    ext = Path(path).suffix.lower() or ".hip"
    if ext not in SCENE_EXTS:
        raise NodeError(f"extension de scène inconnue `{ext}` ({', '.join(SCENE_EXTS)})")
    dc.exists_guard(path, bool(params.get("overwrite")))
    return {"path": str(_resp(dcc_api.houdini_export_scene(path, ext, client=s), "houSaveScene").get("path") or path)}


@flow_node(
    "dcc.hou_save_as",
    "houSaveAs",
    icon="SaveAll",
    inputs=[
        dc.EXEC,
        _S,
        port("path", "path", "Nouveau nom de la scène", "New scene name", "$FLUX/PROJ/shot010_fx.hip", required=True),
    ],
    outputs=[dc.THEN, dc.ERR, port("path", "path", "Scène enregistrée", "Saved scene")],
    params=[
        dc.flag("copy", "Copie : la scène ouverte garde son nom", "Copy: the open scene keeps its name"),
        dc.INCREMENT,
        dc.OVERWRITE,
    ],
    session="houdini",
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=dc.sim(
        lambda i, p: f"enregistrerait sous {i.get('path')}" + (" (copie)" if p.get("copy") else ""),
        lambda i, p: {"path": str(i.get("path") or "")},
        "path",
    ),
    shelf=173,
    aliases=["enregistrer sous", "save as", "copie", "version"],
    doc_fr="Enregistre la scène sous un autre nom ; copy garde le nom de la scène ouverte, incrément ajoute "
    "la version suivante libre (_v001, _v002...).",
    doc_en="Saves the scene under another name; copy keeps the open scene name, increment adds the next "
    "free version (_v001, _v002...).",
)
def hou_save_as(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    path = dc.path_input(ctx, inputs.get("path"), "path")
    if params.get("increment"):
        path = dc.next_version(path)
    dc.exists_guard(path, bool(params.get("overwrite")))
    code = (
        "import pathlib\n_before = hou.hipFile.path()\n"
        f"pathlib.Path({path!r}).parent.mkdir(parents=True, exist_ok=True)\n"
        f"hou.hipFile.save({path!r})\n"
        + ("hou.hipFile.setName(_before)\n" if params.get("copy") else "")
        + f"result = {path!r}\n"
    )
    return {"path": str(dc.call(s, code))}


dc.run_script_node(SOFT, "hou", "Houdini", _S, 174)


# -- export / import ---------------------------------------------------------------------


@flow_node(
    "dcc.hou_export",
    "houExport",
    icon="FileOutput",
    inputs=[
        dc.EXEC,
        _S,
        port("path", "path", "Fichier de sortie", "Output file", "$FLUX/PROJ/geo/rock.bgeo.sc", required=True),
        _NODE,
    ],
    outputs=[
        dc.THEN,
        dc.ERR,
        port("files", "list[path]", "Fichiers écrits", "Written files"),
        port("warnings", "list[str]", "Ce que le fichier ne contient pas", "What the file does not hold"),
    ],
    params=[
        port(
            "format",
            "str",
            "Extension (vide = celle du chemin) : .bgeo.sc .abc .usd .fbx .obj",
            "Extension (empty = the path's): .bgeo.sc .abc .usd .fbx .obj",
            ".abc",
        ),
        port(
            "frame_range",
            "str",
            "Plage (1001-1050) : un fichier anime pour abc / usd",
            "Range (1001-1050): one animated file for abc / usd",
            "1001-1050",
        ),
        port(
            "scope",
            "str",
            "Sans node : sélection (premier node sélectionné)",
            "Without node: selection (first selected node)",
            "selection",
            default="selection",
            choices=("selection",),
            wirable=False,
        ),
        port("options", "dict", "Parms du ROP à régler", "ROP parms to set", {"trange": 1}),
        dc.OVERWRITE,
    ],
    session="houdini",
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=dc.sim(
        lambda i, p: f"exporterait {i.get('node') or 'la sélection'} vers {i.get('path')}",
        lambda i, p: {"files": [str(i.get("path"))] if i.get("path") else [], "warnings": []},
        "path",
    ),
    shelf=175,
    aliases=["exporter", "export", "abc", "bgeo", "usd", "cache"],
    doc_fr="Exporte un node (ou le premier node sélectionné) vers un fichier : réutilise le ROP ou en crée un "
    "(geometry, alembic, usd), règle la sortie et le cuit.",
    doc_en="Exports a node (or the first selected node) to a file: reuses the ROP or creates one (geometry, "
    "alembic, usd), sets the output and cooks it.",
)
def hou_export(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    path = dc.path_input(ctx, inputs.get("path"), "path")
    name = Path(path).name.lower()
    ext = str(params.get("format") or (".bgeo.sc" if name.endswith(".bgeo.sc") else Path(path).suffix)).lower()
    ext = ext if ext.startswith(".") else "." + ext
    dc.exists_guard(path, bool(params.get("overwrite")))
    node = str(inputs.get("node") or "")
    if not node:
        # Only the live session answers state(); the worker is asked in code.
        state = cast("Callable[[], Values] | None", getattr(s, "state", None))
        selected: list[str] | None = state().get("selected_nodes") if state else None
        if selected is None:
            selected = dc.call(s, "result = [n.path() for n in hou.selectedNodes()]")
        if not selected:
            raise NodeError("aucun node : relie `node` ou sélectionne un node dans Houdini")
        node = selected[0]
    result = _resp(
        dcc_api.houdini_export_via_node(
            node, ext, path, dc.frame_range(params.get("frame_range")), params.get("options") or None, client=s
        ),
        "houExport",
    )
    warnings: list[str] = result.get("warnings") or []
    for warning in warnings:
        ctx.log(warning, "warn")
    return {"files": [path], "warnings": warnings}


@flow_node(
    "dcc.hou_import",
    "houImport",
    icon="FileInput",
    inputs=[
        dc.EXEC,
        _S,
        port(
            "path",
            "path",
            "Fichier à importer",
            "File to import",
            "$FLUX/demo/assets/props/chair/geo/modeling/main/live/demo_props_chair_geo_modeling_main_live.usd",
            required=True,
        ),
    ],
    outputs=[dc.THEN, dc.ERR, port("nodes", "list[dcc_node]", "Nodes créés ou modifies", "Created or changed nodes")],
    params=[
        port(
            "mode",
            "str",
            "node : node d'import dans `network` ; référence, payload, sublayer : LOP",
            "node: import node in `network`; reference, payload, sublayer: LOP",
            "node",
            default="node",
            choices=("node", "reference", "payload", "sublayer"),
            wirable=False,
        ),
        port(
            "network",
            "str",
            "Reseau du node d'import (mode node)",
            "Network of the import node (node mode)",
            "/obj/geo1",
            default="/obj",
        ),
    ],
    session="houdini",
    effect=True,
    simulate=dc.sim(
        lambda i, p: f"importerait {i.get('path')} ({p.get('mode') or 'node'})", lambda i, p: {"nodes": []}, "path"
    ),
    shelf=176,
    aliases=["importer", "import", "reference", "charger"],
    doc_fr="Importe un fichier dans Houdini : node d'import adapté à l'extension dans un réseau, ou "
    "Référence / Payload / Sublayer dans un réseau LOP.",
    doc_en="Imports a file into Houdini: an import node fitting the extension in a network, or a "
    "Reference / Payload / Sublayer in a LOP network.",
)
def hou_import(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    path = dc.path_input(ctx, inputs.get("path"), "path")
    mode = str(params.get("mode") or "node")
    if mode == "node":
        got = _resp(
            dcc_api.houdini_create_import_node(str(params.get("network") or "/obj"), path, client=s), "houImport"
        )
    else:
        got = _resp(dcc_api.houdini_import_into_lop(path, mode, abs_path=path, client=s), "houImport")
    node = got.get("node_path") or got.get("node")
    return {"nodes": [node] if node else []}


# -- nodes and parms ---------------------------------------------------------------------

_FIND_CODE = (
    "_root = hou.node({root!r})\n"
    "if _root is None:\n    raise RuntimeError('reseau introuvable : {root}')\n"
    "result = [[n.path(), n.name(), n.type().name()] for n in _root.allSubChildren()]\n"
)


def _find(ctx: NodeContext, inputs: Values, params: Values) -> list[str]:
    s = dc.need_session(ctx, inputs)
    pattern = dc.text_param(ctx, params.get("pattern"), "pattern")
    # rows of [path, name, type]
    rows: list[list[str]] = dc.call(s, _FIND_CODE.format(root=str(params.get("root") or "/")), 120) or []

    keep = dc.name_mask(pattern, [row[1] for row in rows])
    type_pattern = str(params.get("type") or "").strip()
    keep_type = [True] * len(rows)
    if type_pattern:
        keep_type = dc.name_mask(type_pattern, [row[2] for row in rows])
    found: list[str] = []
    for row, name_kept, type_kept in zip(rows, keep, keep_type, strict=True):
        if name_kept and type_kept:
            found.append(row[0])
    return found


_FIND_PARAMS = [
    port("root", "str", "Reseau de depart", "Starting network", "/obj", default="/"),
    port(
        "pattern",
        "pattern",
        "Motif sur le nom des nodes",
        "Pattern on node names",
        "*_OUT ^tmp*",
        required=True,
        default="*",
    ),
    port("type", "pattern", "Motif sur le type (geo, rop_geometry...)", "Pattern on the type", "rop_*"),
]


@flow_node(
    "dcc.hou_find_node",
    "houFindNode",
    icon="Search",
    inputs=[dc.EXEC_OPT, _S],
    outputs=[
        dc.THEN_OPT,
        port("node", "dcc_node", "Premier node trouvé", "First node found", "/obj/geo1/OUT"),
        port("found", "bool", "Vrai si un node est trouve", "True when a node is found", True),
    ],
    params=_FIND_PARAMS,
    session="houdini",
    shelf=177,
    aliases=["chercher", "find", "node"],
    doc_fr="Premier node dont le nom (et le type) passe le motif, sous `root`. Lecture.",
    doc_en="First node whose name (and type) passes the pattern, under `root`. Read only.",
)
def hou_find_node(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    skipped = dc.skip_read(ctx, inputs, {"node": "", "found": False})
    if skipped is not None:
        return skipped
    found = _find(ctx, inputs, params)
    return {"node": found[0] if found else "", "found": bool(found)}


@flow_node(
    "dcc.hou_find_nodes",
    "houFindNodes",
    icon="ScanSearch",
    inputs=[dc.EXEC_OPT, _S],
    outputs=[
        dc.THEN_OPT,
        port("nodes", "list[dcc_node]", "Nodes trouvés", "Nodes found"),
        port("count", "int", "Nombre", "Count", 3),
    ],
    params=_FIND_PARAMS,
    session="houdini",
    shelf=178,
    aliases=["chercher", "find", "nodes", "lister"],
    doc_fr="Tous les nodes dont le nom (et le type) passe le motif, sous `root`. Lecture.",
    doc_en="All nodes whose name (and type) passes the pattern, under `root`. Read only.",
)
def hou_find_nodes(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    skipped = dc.skip_read(ctx, inputs, {"nodes": [], "count": 0})
    if skipped is not None:
        return skipped
    found = _find(ctx, inputs, params)
    return {"nodes": found, "count": len(found)}


@flow_node(
    "dcc.hou_cook_node",
    "houCookNode",
    icon="Flame",
    inputs=[dc.EXEC, _S, _NODE_REQ],
    outputs=[dc.THEN, dc.ERR, port("cooked", "bool", "Vrai une fois cuit", "True once cooked", True)],
    params=[
        port("wait", "bool", "Attendre la fin", "Wait for the end", True, default=True, wirable=False),
        port("frame_range", "str", "Plage (ROP) : 1001-1050", "Range (ROP): 1001-1050", "1001-1050"),
        port("force", "bool", "Forcer (node non ROP)", "Force (non ROP node)", False, default=False),
    ],
    session="houdini",
    effect=True,
    simulate=dc.sim(lambda i, p: f"cuirait {i.get('node')}", lambda i, p: {"cooked": False}),
    shelf=179,
    aliases=["cuire", "cook", "rop", "calculer"],
    doc_fr="Cuit un node : un ROP est rendu (sur sa plage ou `frame_range`), un autre node est recalculé.",
    doc_en="Cooks a node: a ROP is rendered (on its range or `frame_range`), another node is recomputed.",
)
def hou_cook_node(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    node = dc.text_param(ctx, inputs.get("node"), "node")
    is_rop = dc.call(
        s,
        f"_n = hou.node({node!r})\n"
        f"if _n is None:\n    raise RuntimeError('node introuvable : {node}')\n"
        # A ROP: /out (Driver) or a ROP inside a network (it has the execute button).
        "result = _n.type().category().name() == 'Driver' or _n.parm('execute') is not None\n",
    )
    if is_rop:
        _resp(dcc_api.houdini_cook_rop(node, dc.frame_range(params.get("frame_range")), client=s), "houCookNode")
    else:
        dc.call(s, f"hou.node({node!r}).cook(force={bool(params.get('force'))!r})\nresult = True\n")
    return {"cooked": True}


@flow_node(
    "dcc.hou_render",
    "houRender",
    icon="Film",
    inputs=[dc.EXEC, _S, _NODE_REQ],
    outputs=[dc.THEN, dc.ERR, port("files", "list[path]", "Images écrites", "Written images")],
    params=[
        port("frame_range", "str", "Plage : 1001-1050", "Range: 1001-1050", "1001-1050"),
        port(
            "output",
            "path",
            "Sortie ($F4 pour le numéro d'image) ; vide = celle du ROP",
            "Output ($F4 for the frame number); empty = the ROP's",
            "$FLUX/PROJ/render/beauty.$F4.exr",
        ),
        dc.OVERWRITE,
    ],
    session="houdini",
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=dc.sim(
        lambda i, p: f"rendrait {i.get('node')}" + (f" vers {p.get('output')}" if p.get("output") else ""),
        lambda i, p: {"files": []},
    ),
    shelf=180,
    aliases=["rendu", "render", "karma", "mantra", "images"],
    doc_fr="Rend un ROP (Karma, Mantra...) sur une plage, vers `output` si donné. Rend la liste des images écrites.",
    doc_en="Renders a ROP (Karma, Mantra...) on a range, to `output` when given. Returns the written images.",
)
def hou_render(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    node = dc.text_param(ctx, inputs.get("node"), "node")
    output = params.get("output")
    if output:
        output = dc.path_input(ctx, output, "output")
        _resp(dcc_api.houdini_set_rop_output(node, output, client=s), "houRender")
    fr = dc.frame_range(params.get("frame_range"))
    _resp(dcc_api.houdini_cook_rop(node, fr, client=s), "houRender")
    code = (
        f"_n = hou.node({node!r})\n_fr = {list(fr) if fr else None!r}\n"
        "_p = None\nfor _name in ('vm_picture', 'picture', 'sopoutput', 'outputimage', 'lopoutput'):\n"
        "    if _n.parm(_name) is not None:\n        _p = _n.parm(_name)\n        break\n"
        "if _fr:\n    _r = _fr\n"
        "elif _n.parm('f1') is not None:\n"
        "    _r = [int(_n.parm('f1').eval()), int(_n.parm('f2').eval()), int(_n.parm('f3').eval() or 1)]\n"
        "else:\n    _r = [int(hou.frame()), int(hou.frame()), 1]\n"
        "result = [] if _p is None else sorted({_p.evalAtFrame(_f) for _f in range(_r[0], _r[1] + 1, _r[2] or 1)})\n"
    )
    files = dc.texts(dc.call(s, code))
    written: list[str] = []
    for file in files:
        if Path(file).exists():
            written.append(file)
    return {"files": written or files}


@flow_node(
    "dcc.hou_set_parm",
    "houSetParm",
    icon="SlidersHorizontal",
    inputs=[
        dc.EXEC,
        _S,
        _NODE_REQ,
        port("parm", "str", "Nom du parm", "Parm name", "tx", required=True),
        port("value", "any", "Valeur", "Value", 1.5, required=True),
    ],
    outputs=[dc.THEN, dc.ERR],
    session="houdini",
    effect=True,
    simulate=dc.sim(lambda i, p: f"mettrait {i.get('node')}.{i.get('parm')} = {i.get('value')!r}"),
    shelf=181,
    aliases=["parm", "parametre", "set", "regler"],
    doc_fr="Règle la valeur d'un parm d'un node Houdini.",
    doc_en="Sets the value of a parm of a Houdini node.",
)
def hou_set_parm(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    node, parm = dc.text_param(ctx, inputs.get("node"), "node"), dc.text_param(ctx, inputs.get("parm"), "parm")
    dc.call(
        s,
        f"_p = hou.node({node!r}).parm({parm!r})\n"
        f"if _p is None:\n    raise RuntimeError('parm introuvable : {node}/{parm}')\n"
        f"_p.set({dc.literal(inputs.get('value'))})\nresult = True\n",
    )
    return {}


@flow_node(
    "dcc.hou_get_parm",
    "houGetParm",
    icon="Gauge",
    inputs=[dc.EXEC_OPT, _S, _NODE_REQ, port("parm", "str", "Nom du parm", "Parm name", "tx", required=True)],
    outputs=[dc.THEN_OPT, port("value", "any", "Valeur évaluée", "Evaluated value", 1.5)],
    session="houdini",
    shelf=182,
    aliases=["parm", "lire", "get", "valeur"],
    doc_fr="Lit la valeur évaluée d'un parm d'un node Houdini. Lecture.",
    doc_en="Reads the evaluated value of a parm of a Houdini node. Read only.",
)
def hou_get_parm(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    skipped = dc.skip_read(ctx, inputs, {"value": None})
    if skipped is not None:
        return skipped
    s = dc.need_session(ctx, inputs)
    node, parm = dc.text_param(ctx, inputs.get("node"), "node"), dc.text_param(ctx, inputs.get("parm"), "parm")
    return {
        "value": dc.call(
            s,
            f"_p = hou.node({node!r}).parm({parm!r})\n"
            f"if _p is None:\n    raise RuntimeError('parm introuvable : {node}/{parm}')\n"
            "result = _p.eval()\n",
        )
    }


@flow_node(
    "dcc.hou_selected",
    "houSelectedNodes",
    icon="Crosshair",
    inputs=[dc.EXEC_OPT, _S],
    outputs=[dc.THEN_OPT, port("nodes", "list[dcc_node]", "Nodes sélectionnés", "Selected nodes")],
    session="houdini",
    live_only=True,
    shelf=183,
    aliases=["selection", "selected", "choisis"],
    doc_fr="Les nodes sélectionnés dans Houdini (session Live). Lecture.",
    doc_en="The nodes selected in Houdini (Live session). Read only.",
)
def hou_selected(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    skipped = dc.skip_read(ctx, inputs, {"nodes": []})
    if skipped is not None:
        return skipped
    s = dc.need_session(ctx, inputs)
    return {"nodes": dc.texts(dc.call(s, "result = [n.path() for n in hou.selectedNodes()]"))}
