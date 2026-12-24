"""Marvelous Designer nodes."""

from __future__ import annotations

from pathlib import Path

from dcc import api as dcc_api

from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.contract import NodeContext, Values
from flux_flows.nodes.dcc_softs import checked_answer, client_for
from flux_flows.nodes.dcc_verbs import bridge_verb_nodes
from flux_flows.nodes.registry import flow_node, port

_MVD = dc.session_port("marvelous", "Marvelous")


@flow_node(
    "dcc.mvd_export",
    "mvdExport",
    icon="FileOutput",
    inputs=[
        dc.EXEC,
        _MVD,
        port("path", "dir", "Dossier de sortie", "Output folder", "$FLUX/PROJ/cloth/dress", required=True),
        port("name", "str", "Nom des fichiers", "File name", "dress_sim", required=True),
    ],
    outputs=[dc.THEN, dc.ERR, port("files", "list[path]", "Fichiers écrits", "Written files")],
    params=[
        port("format", "str", "abc, obj, fbx, usd, zprj", "abc, obj, fbx, usd, zprj", "abc", default="abc"),
        port("options", "dict", "Options d'export Marvelous", "Marvelous export options", {}),
        dc.flag("with_zprj", "Ajouter le .zprj", "Add the .zprj"),
    ],
    session="marvelous",
    live_only=True,
    effect=True,
    simulate=dc.sim(
        lambda i, p: f"exporterait {i.get('name')} ({p.get('format') or 'abc'}) vers {i.get('path')}",
        lambda i, p: {"files": []},
        "path",
    ),
    shelf=251,
    aliases=["exporter", "export", "abc", "cloth", "simulation"],
    doc_fr="Exporte le projet Marvelous ouvert (abc, obj, fbx, usd, zprj) dans un dossier.",
    doc_en="Exports the open Marvelous project (abc, obj, fbx, usd, zprj) to a folder.",
)
def mvd_export(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    folder = dc.path_input(ctx, inputs.get("path"), "dossier")
    Path(folder).mkdir(parents=True, exist_ok=True)
    config = dcc_api.export_config(
        "marvelous",
        folder,
        dc.text_param(ctx, inputs.get("name"), "name"),
        str(params.get("format") or "abc"),
        params.get("options") or None,
        bool(params.get("with_zprj")),
    )
    resp = checked_answer(client_for(s, "marvelous").export(config), "export Marvelous")
    for warning in dc.texts(resp.get("warnings")):
        ctx.log(warning, "warn")
    return {"files": dc.texts(resp.get("files"))}


@flow_node(
    "dcc.mvd_import",
    "mvdImport",
    icon="FileInput",
    inputs=[
        dc.EXEC,
        _MVD,
        port(
            "path",
            "path",
            "Fichier à importer (avatar, obj, abc...)",
            "File to import",
            "$FLUX/demo/assets/char/body/geo/modeling/main/live/demo_char_body_geo_modeling_main_live.obj",
            required=True,
        ),
    ],
    outputs=[dc.THEN, dc.ERR, port("nodes", "list[dcc_node]", "Fonction d'import utilisée", "Import function used")],
    params=[port("options", "dict", "Options d'import Marvelous", "Marvelous import options", {})],
    session="marvelous",
    live_only=True,
    effect=True,
    simulate=dc.sim(lambda i, p: f"importerait {i.get('path')}", lambda i, p: {"nodes": []}, "path"),
    shelf=252,
    aliases=["importer", "import", "avatar"],
    doc_fr="Importe un fichier dans la scène Marvelous ouverte.",
    doc_en="Imports a file into the open Marvelous scene.",
)
def mvd_import(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    resp = checked_answer(
        client_for(s, "marvelous").import_file(
            dc.path_input(ctx, inputs.get("path"), "path"), params.get("options") or None
        ),
        "import Marvelous",
    )
    return {"nodes": [str(resp.get("function") or "")] if resp.get("function") else []}


@flow_node(
    "dcc.mvd_info",
    "mvdInfo",
    icon="Info",
    inputs=[dc.EXEC_OPT, _MVD],
    outputs=[
        dc.THEN_OPT,
        port("project", "str", "Projet ouvert", "Open project", "dress.zprj"),
        port("formats", "list[str]", "Formats exportables", "Exportable formats"),
    ],
    session="marvelous",
    live_only=True,
    shelf=253,
    aliases=["info", "projet", "formats"],
    doc_fr="Le projet ouvert dans Marvelous et les formats qu'il sait exporter. Lecture.",
    doc_en="The project open in Marvelous and the formats it can export. Read only.",
)
def mvd_info(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    skipped = dc.skip_read(ctx, inputs, {"project": "", "formats": []})
    if skipped is not None:
        return skipped
    resp = checked_answer(client_for(dc.need_session(ctx, inputs), "marvelous").info(), "info Marvelous")
    return {"project": str(resp.get("project") or ""), "formats": dc.texts(resp.get("formats"))}


bridge_verb_nodes(
    "marvelous",
    "mvd",
    "Marvelous Designer",
    _MVD,
    255,
    open_doc=(
        "Projet .zprj (remplace la scène, demande discard_changes)",
        "Project .zprj (replaces the scene, needs discard_changes)",
    ),
    open_example="$FLUX/PROJ/dress_cloth_v003.zprj",
    mesh_new=False,
    save_as_ext=(".zprj",),
    copy_param=False,
    save_as_doc=("Enregistre le projet Marvelous en .zprj", "Saves the Marvelous project as .zprj"),
    save_as_example="$FLUX/PROJ/dress_cloth.zprj",
)
