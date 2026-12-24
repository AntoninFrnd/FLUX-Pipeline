"""ZBrush nodes."""

from __future__ import annotations

from pathlib import Path

from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.contract import NodeContext, NodeError, Values
from flux_flows.nodes.dcc_softs import checked_answer, client_for
from flux_flows.nodes.dcc_verbs import bridge_verb_nodes, release_now, zbrush_released
from flux_flows.nodes.registry import flow_node, port

_ZB = dc.session_port("zbrush", "ZBrush")
ZB_FORMATS = (".ztl", ".obj", ".fbx")


@flow_node(
    "dcc.zb_export",
    "zbExport",
    icon="FileOutput",
    inputs=[
        dc.EXEC,
        _ZB,
        port(
            "path",
            "path",
            "Fichier de sortie (.ztl, .obj, .fbx)",
            "Output file",
            "$FLUX/PROJ/sculpt/head.ztl",
            required=True,
        ),
    ],
    outputs=[dc.THEN, dc.ERR, port("files", "list[path]", "Fichier écrit", "Written file")],
    params=[port("options", "dict", "Options d'export (obj, fbx)", "Export options (obj, fbx)", {}), dc.OVERWRITE],
    session="zbrush",
    live_only=True,
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=dc.sim(lambda i, p: f"exporterait l'outil actif vers {i.get('path')}", lambda i, p: {"files": []}, "path"),
    shelf=261,
    aliases=["exporter", "export", "ztl", "obj", "fbx", "sculpt"],
    doc_fr="Exporte l'outil actif de ZBrush (.ztl, .obj, .fbx selon l'extension). ZBrush est toujours relâche "
    "après, même en cas d'erreur ou d'annulation.",
    doc_en="Exports the active ZBrush tool (.ztl, .obj, .fbx by extension). ZBrush is always released after, "
    "even on error or cancel.",
)
def zb_export(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    path = dc.path_input(ctx, inputs.get("path"), "path")
    ext = Path(path).suffix.lower()
    if ext not in ZB_FORMATS:
        raise NodeError(f"extension `{ext}` : {', '.join(ZB_FORMATS)}")
    dc.exists_guard(path, bool(params.get("overwrite")))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    client = client_for(s, "zbrush")
    zbrush_released(ctx, client)
    try:
        if ext == ".ztl":
            resp = client.export_ztl(path)
        elif ext == ".obj":
            resp = client.export_obj(path, params.get("options") or None)
        else:
            resp = client.export_fbx(path, params.get("options") or None)
        checked_answer(resp, "export ZBrush")
    finally:
        release_now(client)
    return {"files": [path]}


@flow_node(
    "dcc.zb_mesh_info",
    "zbMeshInfo",
    icon="Info",
    inputs=[dc.EXEC_OPT, _ZB],
    outputs=[
        dc.THEN_OPT,
        port(
            "info",
            "dict",
            "Points, polygones, subtools de l'outil actif",
            "Points, polygons, subtools of the active tool",
        ),
    ],
    session="zbrush",
    live_only=True,
    shelf=262,
    aliases=["info", "mesh", "polygones"],
    doc_fr="Points et polygones de l'outil actif de ZBrush. Lecture.",
    doc_en="Points and polygons of the active ZBrush tool. Read only.",
)
def zb_mesh_info(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    skipped = dc.skip_read(ctx, inputs, {"info": {}})
    if skipped is not None:
        return skipped
    return {"info": checked_answer(client_for(dc.need_session(ctx, inputs), "zbrush").get_mesh_info(), "info ZBrush")}


bridge_verb_nodes(
    "zbrush",
    "zb",
    "ZBrush",
    _ZB,
    264,
    open_doc=(
        "Projet .zpr (remplace la scène, demande discard_changes) ou tool .ztl (ajoute un tool). "
        "ZBrush doit attendre FLUX (Export FLUX clique)",
        "Project .zpr (replaces the scene, needs discard_changes) or tool .ztl (adds a tool). "
        "ZBrush must wait for FLUX (Export FLUX clicked)",
    ),
    open_example="$FLUX/PROJ/head_sculpt_v004.zpr",
    mesh_new=False,
    save_as_ext=(".zpr", ".ztl"),
    save_as_doc=(
        "Enregistre le projet (.zpr) ou le tool actif (.ztl, toujours une copie)",
        "Saves the project (.zpr) or the active tool (.ztl, always a copy)",
    ),
    save_as_example="$FLUX/PROJ/head_sculpt.zpr",
    import_kinds=["mesh", "tool"],
    import_doc=(
        "mesh = dans le tool actif (Tool:Import, obj / fbx) ; tool = un .ztl charge comme nouveau tool",
        "mesh = into the active tool (Tool:Import, obj / fbx); tool = a .ztl loaded as a new tool",
    ),
    import_example="$FLUX/PROJ/head_retopo.obj",
)
