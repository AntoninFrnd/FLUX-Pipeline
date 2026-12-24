"""Substance Painter and Designer nodes, with the headless cook of a Designer graph."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from dcc import api as dcc_api

from flux_flows.core.ports import plugged_ports
from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.contract import NodeContext, NodeError, Values
from flux_flows.nodes.dcc_softs import checked_answer, client_for, listed_names
from flux_flows.nodes.dcc_verbs import bridge_verb_nodes
from flux_flows.nodes.registry import flow_node, port

# == Substance Painter ===========================================================================

_SP = dc.session_port("painter", "Painter")


@flow_node(
    "dcc.sp_export",
    "spExport",
    icon="FileOutput",
    inputs=[
        dc.EXEC,
        _SP,
        port(
            "path",
            "dir",
            "Dossier de sortie des textures",
            "Texture output folder",
            "$FLUX/PROJ/textures/chair",
            required=True,
        ),
    ],
    outputs=[dc.THEN, dc.ERR, port("files", "list[path]", "Textures écrites", "Written textures")],
    params=[
        port(
            "preset",
            "str",
            "Preset d'export de Painter",
            "Painter export preset",
            "PBR Metallic Roughness",
            default="PBR Metallic Roughness",
        ),
        port("format", "str", "Format (png, exr, tif...)", "Format", "png", default="png"),
        port("bit_depth", "str", "Profondeur (8, 16, 16f, 32f)", "Bit depth", "8", default="8"),
        port("size", "int", "Largeur en pixels (vide = celle du texture set)", "Width in pixels", 2048),
        port("texture_sets", "list[str]", "Texture sets (vide = tous)", "Texture sets (empty = all)", ["body"]),
        port("maps", "list[str]", "Maps du preset (vide = toutes)", "Preset maps (empty = all)", ["BaseColor"]),
    ],
    session="painter",
    live_only=True,
    effect=True,
    simulate=dc.sim(lambda i, p: f"exporterait les textures vers {i.get('path')}", lambda i, p: {"files": []}, "path"),
    shelf=231,
    aliases=["exporter", "textures", "export", "painter"],
    doc_fr="Exporte les textures du projet Painter ouvert dans un dossier, avec un preset.",
    doc_en="Exports the textures of the open Painter project to a folder, with a preset.",
)
def sp_export(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    folder = dc.path_input(ctx, inputs.get("path"), "dossier")
    Path(folder).mkdir(parents=True, exist_ok=True)
    config = dcc_api.export_config(
        "painter",
        folder,
        str(params.get("preset") or "PBR Metallic Roughness"),
        str(params.get("format") or "png"),
        str(params.get("bit_depth") or "8"),
        params.get("texture_sets") or None,
        params.get("size") or None,
        maps=params.get("maps") or None,
    )
    resp = checked_answer(client_for(s, "painter").export(config), "export Painter")
    return {"files": dc.texts(resp.get("files"))}


@flow_node(
    "dcc.sp_info",
    "spInfo",
    icon="Info",
    inputs=[dc.EXEC_OPT, _SP],
    outputs=[
        dc.THEN_OPT,
        port("info", "dict", "Projet ouvert", "Open project"),
        port("texture_sets", "list[str]", "Texture sets", "Texture sets"),
    ],
    session="painter",
    live_only=True,
    shelf=232,
    aliases=["info", "texture sets", "projet"],
    doc_fr="Le projet ouvert dans Painter et ses texture sets. Lecture.",
    doc_en="The project open in Painter and its texture sets. Read only.",
)
def sp_info(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    skipped = dc.skip_read(ctx, inputs, {"info": {}, "texture_sets": []})
    if skipped is not None:
        return skipped
    resp = checked_answer(client_for(dc.need_session(ctx, inputs), "painter").info(), "info Painter")
    sets = listed_names(resp.get("texture_sets"))
    return {"info": resp, "texture_sets": sets}


@flow_node(
    "dcc.sp_open_scene",
    "spOpenScene",
    icon="FolderOpen",
    inputs=[
        dc.EXEC,
        _SP,
        port("path", "path", "Projet à ouvrir (.spp)", "Project to open (.spp)", "$FLUX/PROJ/chair_tex_v003.spp"),
        port(
            "mesh",
            "path",
            "Mesh d'un nouveau projet (ignore path)",
            "Mesh of a new project (path ignored)",
            "$FLUX/PROJ/chair_mod.fbx",
        ),
    ],
    outputs=[dc.THEN, dc.ERR, port("scene", "path", "Projet ouvert (vide si nouveau)", "Opened project")],
    params=[dc.DISCARD],
    session="painter",
    live_only=True,
    effect=True,
    destructive=dc.IF_DISCARD,
    simulate=dc.sim(
        lambda i, p: f"créerait un projet depuis {i.get('mesh')}" if i.get("mesh") else f"ouvrirait {i.get('path')}",
        lambda i, p: {"scene": str(i.get("path") or "")},
    ),
    shelf=234,
    aliases=["ouvrir", "open", "projet", "spp", "nouveau", "mesh"],
    doc_fr="Ouvre un projet Painter, ou en crée un depuis un mesh. Refuse si le projet courant a des "
    "modifications non enregistrées, sauf discard_changes.",
    doc_en="Opens a Painter project, or creates one from a mesh. Refused when the current project has unsaved "
    "changes, unless discard_changes.",
)
def sp_open_scene(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    mesh = dc.path_input(ctx, inputs.get("mesh"), "mesh") if inputs.get("mesh") not in (None, "") else ""
    path = "" if mesh else dc.path_input(ctx, inputs.get("path"), "path")
    resp = checked_answer(
        client_for(s, "painter").open_project(path=path, mesh=mesh, discard=bool(params.get("discard_changes"))),
        "ouverture Painter",
    )
    return {"scene": str(resp.get("project") or "")}


@flow_node(
    "dcc.sp_save_scene",
    "spSaveScene",
    icon="Save",
    inputs=[dc.EXEC, _SP],
    outputs=[dc.THEN, dc.ERR, port("path", "path", "Projet enregistré", "Saved project")],
    session="painter",
    live_only=True,
    effect=True,
    simulate=dc.sim(lambda i, p: "sauverait le projet en place", lambda i, p: {"path": ""}),
    shelf=235,
    aliases=["enregistrer", "save"],
    doc_fr="Enregistre le projet Painter en place (un projet jamais enregistré demande spSaveAs).",
    doc_en="Saves the Painter project in place (a never saved project needs spSaveAs).",
)
def sp_save_scene(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    resp = checked_answer(client_for(dc.need_session(ctx, inputs), "painter").save(), "enregistrement Painter")
    return {"path": str(resp.get("project") or "")}


@flow_node(
    "dcc.sp_save_as",
    "spSaveAs",
    icon="SaveAll",
    inputs=[
        dc.EXEC,
        _SP,
        port(
            "path",
            "path",
            "Nouveau nom du projet (.spp)",
            "New project name (.spp)",
            "$FLUX/PROJ/chair_tex.spp",
            required=True,
        ),
    ],
    outputs=[dc.THEN, dc.ERR, port("path", "path", "Projet enregistré", "Saved project")],
    params=[
        dc.flag("copy", "Copie : le projet ouvert garde son nom", "Copy: the open project keeps its name"),
        dc.INCREMENT,
        dc.OVERWRITE,
    ],
    session="painter",
    live_only=True,
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=dc.sim(
        lambda i, p: f"enregistrerait sous {i.get('path')}", lambda i, p: {"path": str(i.get("path") or "")}, "path"
    ),
    shelf=236,
    aliases=["enregistrer sous", "save as", "version", "copie"],
    doc_fr="Enregistre le projet sous un autre nom (copy : le projet ouvert garde son nom ; incrément : version "
    "suivante libre).",
    doc_en="Saves the project under another name (copy: the open project keeps its name; increment: next free "
    "version).",
)
def sp_save_as(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    path = dc.path_input(ctx, inputs.get("path"), "path")
    if not path.lower().endswith(".spp"):
        raise NodeError("spSaveAs : un projet Painter finit par .spp", code="E_PARAM_INVALID")
    if params.get("increment"):
        path = dc.next_version(path)
    dc.exists_guard(path, bool(params.get("overwrite")))
    resp = checked_answer(
        client_for(s, "painter").save_as(path, copy=bool(params.get("copy"))), "enregistrement Painter"
    )
    return {"path": str(resp.get("project") or path)}


SP_USAGES = [
    "texture",
    "alpha",
    "environment",
    "smart_material",
    "smart_mask",
    "material",
    "brush",
    "filter",
    "generator",
]


@flow_node(
    "dcc.sp_import",
    "spImport",
    icon="FileInput",
    inputs=[
        dc.EXEC,
        _SP,
        port("path", "path", "Fichier à importer", "File to import", "$FLUX/PROJ/chair_mod.fbx", required=True),
    ],
    outputs=[
        dc.THEN,
        dc.ERR,
        port("url", "str", "Ressource ajoutée (vide pour un mesh)", "Added resource (empty for a mesh)"),
    ],
    params=[
        port(
            "kind",
            "str",
            "mesh = remplace le mesh du projet ; resource = ajoute à l'étagère du projet",
            "mesh = replaces the project mesh; resource = adds to the project shelf",
            "resource",
            default="resource",
            choices=["resource", "mesh"],
            wirable=False,
        ),
        port(
            "usage",
            "str",
            "Type de ressource (texture, alpha, smart_material...)",
            "Resource type (texture, alpha, smart_material...)",
            "texture",
            default="texture",
            choices=SP_USAGES,
            wirable=False,
        ),
    ],
    session="painter",
    live_only=True,
    effect=True,
    simulate=dc.sim(
        lambda i, p: (
            f"remplacerait le mesh par {i.get('path')}"
            if p.get("kind") == "mesh"
            else f"importerait {i.get('path')} ({p.get('usage') or 'texture'})"
        ),
        lambda i, p: {"url": ""},
        "path",
    ),
    shelf=237,
    aliases=["importer", "import", "mesh", "texture", "ressource", "retake"],
    doc_fr="Importe dans le projet Painter ouvert : remplace le mesh (retake modélisation) ou ajoute une "
    "ressource (texture, smart material...) à l'étagère du projet.",
    doc_en="Imports into the open Painter project: replaces the mesh (modeling retake) or adds a resource "
    "(texture, smart material...) to the project shelf.",
)
def sp_import(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    path = dc.path_input(ctx, inputs.get("path"), "path")
    if not Path(path).exists():
        raise NodeError(f"fichier introuvable : {path}")
    resp = checked_answer(
        client_for(s, "painter").import_file(
            path, kind=str(params.get("kind") or "resource"), usage=str(params.get("usage") or "texture")
        ),
        "import Painter",
    )
    return {"url": str(resp.get("url") or "")}


dc.run_script_node("painter", "sp", "Substance Painter", _SP, 238)


# == Substance Designer ===========================================================================

_SD = dc.session_port("designer", "Designer")


@flow_node(
    "dcc.sd_export",
    "sdExport",
    icon="FileOutput",
    inputs=[
        dc.EXEC,
        _SD,
        port("path", "dir", "Dossier de sortie", "Output folder", "$FLUX/PROJ/textures/rock", required=True),
    ],
    outputs=[dc.THEN, dc.ERR, port("files", "list[path]", "Fichiers écrits", "Written files")],
    params=[
        port(
            "graphs",
            "list[any]",
            "Graphs : {package, graph, outputs} (vide = le graph ouvert)",
            "Graphs: {package, graph, outputs} (empty = the open graph)",
            [],
        ),
        port("format", "str", "Format des maps", "Map format", "png", default="png"),
        port("size", "int", "Largeur en pixels (vide = celle du graph)", "Width in pixels", 2048),
        port("bit_depth", "str", "8, 16, 16f, 32f (vide = celle du graph)", "Bit depth", "16"),
        port("maps", "bool", "Exporter les maps", "Export the maps", True, default=True, wirable=False),
        dc.flag("sbsar", "Exporter le .sbsar", "Export the .sbsar"),
        dc.flag("sbs", "Copier le .sbs", "Copy the .sbs"),
    ],
    session="designer",
    live_only=True,
    effect=True,
    simulate=dc.sim(lambda i, p: f"exporterait vers {i.get('path')}", lambda i, p: {"files": []}, "path"),
    shelf=241,
    aliases=["exporter", "export", "sbsar", "maps"],
    doc_fr="Exporte les maps, le .sbsar et / ou le .sbs du graph ouvert (ou des graphs donnes) dans un dossier.",
    doc_en="Exports the maps, the .sbsar and / or the .sbs of the open graph (or the given graphs) to a folder.",
)
def sd_export(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    s = dc.need_session(ctx, inputs)
    folder = dc.path_input(ctx, inputs.get("path"), "dossier")
    Path(folder).mkdir(parents=True, exist_ok=True)
    config = dcc_api.export_config(
        "designer",
        folder,
        params.get("graphs") or None,
        str(params.get("format") or "png"),
        params.get("size") or None,
        str(params.get("bit_depth") or "") or None,
        maps=params.get("maps", True) is not False,
        sbsar=bool(params.get("sbsar")),
        sbs=bool(params.get("sbs")),
    )
    resp = checked_answer(client_for(s, "designer").export(config), "export Designer")
    return {"files": dc.texts(resp.get("files"))}


@flow_node(
    "dcc.sd_info",
    "sdInfo",
    icon="Info",
    inputs=[dc.EXEC_OPT, _SD],
    outputs=[dc.THEN_OPT, port("info", "dict", "Packages, graphs, sorties ouverts", "Open packages, graphs, outputs")],
    session="designer",
    live_only=True,
    shelf=242,
    aliases=["info", "graphs", "packages"],
    doc_fr="Les packages et graphs ouverts dans Designer. Lecture.",
    doc_en="The packages and graphs open in Designer. Read only.",
)
def sd_info(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    skipped = dc.skip_read(ctx, inputs, {"info": {}})
    if skipped is not None:
        return skipped
    return {"info": checked_answer(client_for(dc.need_session(ctx, inputs), "designer").info(), "info Designer")}


def find_sbscooker() -> Path | None:
    """sbscooker next to the Designer executable (configured or detected)."""
    name = "sbscooker.exe" if os.name == "nt" else "sbscooker"
    programs = plugged_ports().programs
    try:
        exe = programs.dcc_exe("substance_designer")
    except Exception:  # noqa: BLE001 - no config yet
        exe = None
    if not exe:
        return None
    start = Path(exe).parent
    for folder in (start, start.parent, start / "bin"):
        if (folder / name).is_file():
            return folder / name
    return None


def _sim_cook(_ctx: NodeContext, inputs: Values, _params: Values) -> Values:
    dest = str(inputs.get("dest") or "")
    line = {"kind": "dcc", "text_fr": f"cuirait {inputs.get('source')} en .sbsar", "path": dest}
    return {"lines": [line], "outputs": {"path": dest}}


@flow_node(
    "dcc.sd_cook",
    "sdCook",
    icon="Flame",
    inputs=[
        dc.EXEC,
        port("session", "session[designer]", "Session Designer (facultative)", "Designer session (optional)"),
        port("source", "path", "Package .sbs", ".sbs package", "$FLUX/PROJ/sbs/rock.sbs", required=True),
        port(
            "dest",
            "path",
            "Fichier .sbsar à écrire",
            ".sbsar file to write",
            "$FLUX/PROJ/sbsar/rock.sbsar",
            required=True,
        ),
    ],
    outputs=[dc.THEN, dc.ERR, port("path", "path", ".sbsar écrit", "Written .sbsar")],
    params=[dc.OVERWRITE],
    effect=True,
    destructive=dc.IF_OVERWRITE,
    simulate=_sim_cook,
    shelf=243,
    aliases=["cuire", "cook", "sbsar", "sbscooker"],
    doc_fr="Cuit un .sbs en .sbsar avec sbscooker (à côté de Designer), sans ouvrir Designer.",
    doc_en="Cooks a .sbs into a .sbsar with sbscooker (next to Designer), without opening Designer.",
)
def sd_cook(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    source = Path(dc.path_input(ctx, inputs.get("source"), "source"))
    dest = Path(dc.path_input(ctx, inputs.get("dest"), "dest"))
    if not source.is_file():
        raise NodeError(f"package introuvable : {source}")
    if dest.suffix.lower() != ".sbsar":
        raise NodeError("dest doit finir par .sbsar")
    dc.exists_guard(str(dest), bool(params.get("overwrite")))
    cooker = find_sbscooker()
    if cooker is None:
        raise NodeError("sbscooker introuvable (à côté de Substance Designer : Paramètres > Logiciels)")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [str(cooker), "--inputs", str(source), "--output-path", str(dest.parent), "--output-name", dest.stem],
            check=True,
            capture_output=True,
            timeout=600,
        )
    except subprocess.CalledProcessError as exc:
        raise NodeError(f"sbscooker a échoué : {(exc.stderr or b'').decode('utf-8', 'replace')[-400:]}") from None
    except subprocess.TimeoutExpired:
        raise NodeError("sbscooker : timeout (600 s)") from None
    if not dest.is_file():
        raise NodeError("sbscooker n'a rien écrit")
    return {"path": str(dest)}


bridge_verb_nodes(
    "designer",
    "sd",
    "Substance Designer",
    _SD,
    245,
    open_doc=(
        "Package .sbs à charger (s'ajoute aux packages ouverts)",
        "Package .sbs to load (added to the open packages)",
    ),
    open_example="$FLUX/PROJ/wood_planks_v002.sbs",
    mesh_new=False,
    discard_param=False,
    save_as_ext=(".sbs",),
    copy_param=False,
    save_as_doc=(
        "Enregistre le package du graphe courant sous un nouveau .sbs (il devient son fichier)",
        "Saves the current graph's package as a new .sbs (it becomes its file)",
    ),
    save_as_example="$FLUX/PROJ/wood_planks.sbs",
    import_kinds=["bitmap", "mesh"],
    import_doc=(
        "bitmap ou mesh lie dans les ressources du package du graphe courant",
        "bitmap or mesh linked into the resources of the current graph's package",
    ),
    import_example="$FLUX/PROJ/wood_scan.png",
)
