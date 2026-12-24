"""Nuke nodes. Nuke runs the code with exec(code, {"nuke"}, locals): no comprehension over a local name."""

from __future__ import annotations

from pathlib import Path

from dcc import api as dcc_api

from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.contract import NodeContext, NodeError, Values
from flux_flows.nodes.registry import flow_node, port

_NK = dc.session_port("nuke", "Nuke")


@flow_node(
    "dcc.nk_open_scene",
    "nkOpenScene",
    icon="FolderOpen",
    inputs=[
        dc.EXEC,
        _NK,
        port("path", "path", "Script à ouvrir (.nk)", "Script to open (.nk)", "$FLUX/PROJ/shot010_comp_v004.nk"),
    ],
    outputs=[dc.THEN, dc.ERR, port("scene", "path", "Script ouvert", "Opened script")],
    params=[dc.flag("new", "Script vide (ignore path)", "Empty script (path ignored)"), dc.DISCARD],
    session="nuke",
    live_only=True,
    effect=True,
    destructive=dc.IF_DISCARD,
    simulate=dc.sim(
        lambda i, p: "viderait le script" if p.get("new") else f"ouvrirait {i.get('path')}",
        lambda i, p: {"scene": str(i.get("path") or "")},
        "path",
    ),
    shelf=211,
    aliases=["ouvrir", "open", "script", "nk"],
    doc_fr="Ouvre un script Nuke (ou un script vide). Refuse si le script courant a des modifications non "
    "enregistrées, sauf discard_changes.",
    doc_en="Opens a Nuke script (or an empty one). Refused when the current script has unsaved changes, unless "
    "discard_changes.",
)
def nk_open_scene(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    new = bool(params.get("new"))
    path = "" if new else dc.path_input(ctx, inputs.get("path"), "path")
    code = (
        f"if nuke.root().modified() and not {bool(params.get('discard_changes'))!r}:\n"
        "    raise RuntimeError('script modifie non enregistre : enregistre-le ou coche discard_changes')\n"
        "nuke.root().setModified(False)\nnuke.scriptClear()\n"
        + ("" if new else f"nuke.scriptOpen({path!r})\n")
        + "result = nuke.root().name()\n"
    )
    return {"scene": str(dc.call(s, code))}


@flow_node(
    "dcc.nk_save_scene",
    "nkSaveScene",
    icon="Save",
    inputs=[
        dc.EXEC,
        _NK,
        port(
            "path",
            "path",
            "Vide = en place ; sinon enregistre sous ce nom",
            "Empty = in place; else saved under this name",
            "",
        ),
    ],
    outputs=[dc.THEN, dc.ERR, port("path", "path", "Script enregistré", "Saved script")],
    params=[dc.OVERWRITE],
    session="nuke",
    live_only=True,
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=dc.sim(
        lambda i, p: "sauverait le script" + (f" sous {i.get('path')}" if i.get("path") else " en place"),
        lambda i, p: {"path": str(i.get("path") or "")},
        "path",
    ),
    shelf=212,
    aliases=["enregistrer", "save"],
    doc_fr="Enregistre le script Nuke en place, ou sous un autre nom.",
    doc_en="Saves the Nuke script in place, or under another name.",
)
def nk_save_scene(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    if inputs.get("path") in (None, ""):
        return {"path": str(dc.call(s, "nuke.scriptSave()\nresult = nuke.root().name()\n"))}
    path = dc.path_input(ctx, inputs.get("path"), "path")
    dc.exists_guard(path, bool(params.get("overwrite")))
    return {"path": str(dc.call(s, dcc_api.nuke_script_save_code(path)))}


@flow_node(
    "dcc.nk_save_as",
    "nkSaveAs",
    icon="SaveAll",
    inputs=[
        dc.EXEC,
        _NK,
        port("path", "path", "Nouveau nom du script", "New script name", "$FLUX/PROJ/shot010_comp.nk", required=True),
    ],
    outputs=[dc.THEN, dc.ERR, port("path", "path", "Script enregistré", "Saved script")],
    params=[
        dc.flag("copy", "Copie : le script ouvert garde son nom", "Copy: the open script keeps its name"),
        dc.INCREMENT,
        dc.OVERWRITE,
    ],
    session="nuke",
    live_only=True,
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=dc.sim(
        lambda i, p: f"enregistrerait sous {i.get('path')}", lambda i, p: {"path": str(i.get("path") or "")}, "path"
    ),
    shelf=213,
    aliases=["enregistrer sous", "save as", "version"],
    doc_fr="Enregistre le script sous un autre nom (copy : le script ouvert garde son nom ; incrément : version "
    "suivante libre).",
    doc_en="Saves the script under another name (copy: the open script keeps its name; increment: next free version).",
)
def nk_save_as(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    path = dc.path_input(ctx, inputs.get("path"), "path")
    if params.get("increment"):
        path = dc.next_version(path)
    dc.exists_guard(path, bool(params.get("overwrite")))
    code = "_before = nuke.root().name()\n" + dcc_api.nuke_script_save_code(path) + "\n"
    if params.get("copy"):
        code += "nuke.root()['name'].setValue(_before)\n"
    return {"path": str(dc.call(s, code))}


dc.run_script_node("nuke", "nk", "Nuke", _NK, 214)


@flow_node(
    "dcc.nk_export",
    "nkExport",
    icon="FileOutput",
    inputs=[
        dc.EXEC,
        _NK,
        port(
            "path",
            "path",
            "Fichier de sortie (#### ou %04d pour une séquence)",
            "Output file (#### or %04d for a sequence)",
            "$FLUX/PROJ/comp/shot010.%04d.exr",
            required=True,
        ),
        port("node", "dcc_node", "Node à écrire (vide = selection)", "Node to write (empty = selection)", "Merge1"),
    ],
    outputs=[
        dc.THEN,
        dc.ERR,
        port("files", "list[path]", "Fichier écrit (motif pour une séquence)", "Written file (pattern for a sequence)"),
    ],
    params=[
        port(
            "frame_range",
            "str",
            "Plage : 1001-1050 (vide = image courante)",
            "Range (empty = current frame)",
            "1001-1050",
        ),
        port("options", "dict", "Knobs du Write (file_type, datatype...)", "Write knobs", {"file_type": "exr"}),
        port("colorspace", "str", "Espace couleur du Write", "Write colorspace", "ACES - ACEScg"),
        dc.OVERWRITE,
    ],
    session="nuke",
    live_only=True,
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=dc.sim(
        lambda i, p: f"écrirait {i.get('node') or 'la sélection'} vers {i.get('path')}",
        lambda i, p: {"files": [str(i.get("path"))] if i.get("path") else []},
        "path",
    ),
    shelf=215,
    aliases=["exporter", "write", "export", "exr"],
    doc_fr="Écrit un node (ou la sélection) avec un Write temporaire, sur une plage ou l'image courante.",
    doc_en="Writes a node (or the selection) with a temporary Write, on a range or the current frame.",
)
def nk_export(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    path = dc.path_input(ctx, inputs.get("path"), "path")
    if "%" not in path and "#" not in path:
        dc.exists_guard(path, bool(params.get("overwrite")))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    fr = dc.frame_range(params.get("frame_range"))
    code = dcc_api.nuke_write_export_code(
        path,
        params.get("options") or None,
        fr[0] if fr else None,
        fr[1] if fr else None,
        str(inputs.get("node") or "") or None,
        str(params.get("colorspace") or "") or dcc_api.nuke_default_write_colorspace(),
    )
    return {"files": [str(dc.call(s, code))]}


@flow_node(
    "dcc.nk_import",
    "nkImport",
    icon="FileInput",
    inputs=[
        dc.EXEC,
        _NK,
        port(
            "path",
            "path",
            "Image ou séquence à lire",
            "Image or sequence to read",
            "$FLUX/PROJ/render/beauty.%04d.exr",
            required=True,
        ),
    ],
    outputs=[dc.THEN, dc.ERR, port("nodes", "list[dcc_node]", "Read créé", "Created Read")],
    params=[
        port("frame_range", "str", "Plage de la séquence : 1001-1050", "Sequence range", "1001-1050"),
        port("colorspace", "str", "Espace couleur du Read", "Read colorspace", "rendering", default="rendering"),
    ],
    session="nuke",
    live_only=True,
    effect=True,
    simulate=dc.sim(lambda i, p: f"lirait {i.get('path')}", lambda i, p: {"nodes": []}, "path"),
    shelf=216,
    aliases=["importer", "read", "lire", "import"],
    doc_fr="Crée un Read dans Nuke pour une image ou une séquence.",
    doc_en="Creates a Read in Nuke for an image or a sequence.",
)
def nk_import(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    fr = dc.frame_range(params.get("frame_range"))
    code = dcc_api.nuke_read_node_code(
        dc.path_input(ctx, inputs.get("path"), "path"),
        fr[0] if fr else None,
        fr[1] if fr else None,
        str(params.get("colorspace") or "rendering"),
    )
    return {"nodes": [str(dc.call(s, code))]}


@flow_node(
    "dcc.nk_render",
    "nkRender",
    icon="Film",
    inputs=[dc.EXEC, _NK, port("node", "dcc_node", "Write à exécuter", "Write to execute", "Write1", required=True)],
    outputs=[dc.THEN, dc.ERR, port("files", "list[path]", "Images écrites", "Written images")],
    params=[
        port(
            "frame_range",
            "str",
            "Plage : 1001-1050 (vide = celle du script)",
            "Range (empty = the script's)",
            "1001-1050",
        ),
        dc.OVERWRITE,
    ],
    session="nuke",
    live_only=True,
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=dc.sim(lambda i, p: f"rendrait le Write {i.get('node')}", lambda i, p: {"files": []}),
    shelf=217,
    aliases=["rendu", "render", "write", "executer"],
    doc_fr="Exécute un Write existant avec ses réglages, sur une plage. Refuse d'écraser la première image sans "
    "overwrite.",
    doc_en="Executes an existing Write with its settings, on a range. Refuses to overwrite the first image "
    "without overwrite.",
)
def nk_render(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    node = dc.text_param(ctx, inputs.get("node"), "node")
    fr = dc.frame_range(params.get("frame_range"))
    head = (
        f"_w = nuke.toNode({node!r})\n"
        f"if _w is None or _w.Class() != 'Write':\n    raise RuntimeError('Write introuvable : {node}')\n"
        + (
            f"_a, _b = {fr[0]}, {fr[1]}\n"
            if fr
            else "_a, _b = int(nuke.root()['first_frame'].value()), int(nuke.root()['last_frame'].value())\n"
        )
    )
    first = dc.call(s, head + "result = _w['file'].evaluate(_a)\n")
    if first and Path(str(first)).exists() and not params.get("overwrite"):
        raise NodeError(f"{first} existe déjà : coche overwrite pour l'écraser")
    code = head + (
        "nuke.execute(_w, _a, _b)\nresult = []\n"
        "for _f in range(_a, _b + 1):\n    result.append(_w['file'].evaluate(_f))\n"
    )
    return {"files": dc.texts(dc.call(s, code))}


@flow_node(
    "dcc.nk_find_nodes",
    "nkFindNodes",
    icon="ScanSearch",
    inputs=[dc.EXEC_OPT, _NK],
    outputs=[
        dc.THEN_OPT,
        port("nodes", "list[dcc_node]", "Nodes trouvés", "Nodes found"),
        port("count", "int", "Nombre", "Count", 2),
    ],
    params=[
        port(
            "pattern", "pattern", "Motif sur le nom", "Pattern on the name", "Write* ^*_tmp", required=True, default="*"
        ),
        port("class", "str", "Classe Nuke (Write, Read...), vide = toutes", "Nuke class, empty = all", "Write"),
    ],
    session="nuke",
    live_only=True,
    shelf=218,
    aliases=["chercher", "find", "nodes", "write"],
    doc_fr="Les nodes du script dont le nom passe le motif (et de la classe donnée). Lecture.",
    doc_en="The script nodes whose name passes the pattern (and of the given class). Read only.",
)
def nk_find_nodes(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    skipped = dc.skip_read(ctx, inputs, {"nodes": [], "count": 0})
    if skipped is not None:
        return skipped
    s = dc.need_session(ctx, inputs)
    code = "result = [[n.fullName(), n.Class()] for n in nuke.allNodes(recurseGroups=True)]\n"
    rows: list[list[str]] = dc.call(s, code) or []
    kind = str(params.get("class") or "").strip()
    if kind:
        rows = [row for row in rows if row[1] == kind]
    keep = dc.name_mask(dc.text_param(ctx, params.get("pattern"), "pattern"), [row[0] for row in rows])
    found = [row[0] for row, kept in zip(rows, keep, strict=True) if kept]
    return {"nodes": found, "count": len(found)}
