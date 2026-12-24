"""Mari nodes."""

from __future__ import annotations

from pathlib import Path

from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.contract import NodeContext, Values
from flux_flows.nodes.dcc_softs import checked_answer, client_for, listed_names
from flux_flows.nodes.dcc_verbs import bridge_verb_nodes
from flux_flows.nodes.registry import flow_node, port

_MARI = dc.session_port("mari", "Mari")


@flow_node(
    "dcc.mari_export",
    "mariExport",
    icon="FileOutput",
    inputs=[
        dc.EXEC,
        _MARI,
        port("path", "dir", "Dossier de sortie", "Output folder", "$FLUX/PROJ/textures/chair", required=True),
    ],
    outputs=[dc.THEN, dc.ERR, port("files", "list[path]", "Textures écrites", "Written textures")],
    params=[
        port(
            "format",
            "str",
            "tif, exr, png (auto = sans perte)",
            "tif, exr, png (auto = lossless)",
            "tif",
            default="tif",
        ),
        port("channels", "list[str]", "Channels (vide = tous)", "Channels (empty = all)", ["BaseColor"]),
        port("formats", "dict", "Format par channel", "Format per channel", {}),
        port("sizes", "dict", "Taille par channel", "Size per channel", {}),
    ],
    session="mari",
    live_only=True,
    effect=True,
    simulate=dc.sim(lambda i, p: f"exporterait les channels vers {i.get('path')}", lambda i, p: {"files": []}, "path"),
    shelf=271,
    aliases=["exporter", "export", "textures", "udim"],
    doc_fr="Exporte les channels de la geo courante de Mari dans un dossier (un export à la fois).",
    doc_en="Exports the channels of Mari's current geo to a folder (one export at a time).",
)
def mari_export(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    folder = dc.path_input(ctx, inputs.get("path"), "dossier")
    Path(folder).mkdir(parents=True, exist_ok=True)
    resp = checked_answer(
        client_for(s, "mari").export(
            folder,
            str(params.get("format") or "tif"),
            params.get("channels") or None,
            params.get("formats") or None,
            params.get("sizes") or None,
        ),
        "export Mari",
    )
    return {"files": dc.texts(resp.get("files"))}


@flow_node(
    "dcc.mari_info",
    "mariInfo",
    icon="Info",
    inputs=[dc.EXEC_OPT, _MARI],
    outputs=[
        dc.THEN_OPT,
        port("geo", "str", "Geo courante", "Current geo", "chair_geo"),
        port("channels", "list[str]", "Channels", "Channels"),
    ],
    session="mari",
    live_only=True,
    shelf=272,
    aliases=["info", "channels", "geo"],
    doc_fr="La geo courante de Mari et ses channels. Lecture.",
    doc_en="Mari's current geo and its channels. Read only.",
)
def mari_info(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    skipped = dc.skip_read(ctx, inputs, {"geo": "", "channels": []})
    if skipped is not None:
        return skipped
    resp = checked_answer(client_for(dc.need_session(ctx, inputs), "mari").info(), "info Mari")
    channels = listed_names(resp.get("channels"))
    return {"geo": str(resp.get("geo") or ""), "channels": channels}


bridge_verb_nodes(
    "mari",
    "mari",
    "Mari",
    _MARI,
    274,
    open_doc=(
        "Projet Mari : son nom dans le cache Mari, ou une archive .mra",
        "Mari project: its name in the Mari cache, or a .mra archive",
    ),
    open_example="chair_tex",
    mesh_new=True,
    save_as_ext=(".mra",),
    copy_param=False,
    save_as_doc=(
        "Archive le projet Mari en .mra (le projet reste dans le cache, toujours une copie)",
        "Archives the Mari project as .mra (the project stays in the cache, always a copy)",
    ),
    save_as_example="$FLUX/PROJ/chair_tex.mra",
    import_kinds=["image", "object", "version"],
    import_doc=(
        "image = dans l'Image Manager ; object = nouvel objet ; version = nouvelle version de "
        "géométrie de l'objet courant (retake)",
        "image = into the Image Manager; object = new object; version = new geometry version "
        "of the current object (retake)",
    ),
    import_example="$FLUX/PROJ/chair_mod.obj",
)
