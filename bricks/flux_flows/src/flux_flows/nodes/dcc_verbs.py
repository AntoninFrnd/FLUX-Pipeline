"""Nodes made from the verbs a bridge declares.

ZBrush is always released after its calls, even on error, timeout or cancel."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

from flux_flows.bridges.session import RUN_SOFTS, Session
from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.contract import NodeContext, NodeError, Values
from flux_flows.nodes.dcc_softs import checked_answer, client_for
from flux_flows.nodes.registry import Port, flow_node, port

# Same bridge protocol for all: {"action": open | save | save_as | import | run}. Painter has
# its own nodes above (first one done, validated live 2026-10-24).


def _verb(ctx: NodeContext, inputs: Values, soft: str, payload: Values, what: str, timeout: float = 1800.0) -> Values:
    client = client_for(dc.need_session(ctx, inputs), soft)
    if soft != "zbrush":
        return checked_answer(client.verb(payload, timeout), what)

    # ZBrush stays frozen between the verbs of one run (open then save...): released at the
    # end of the run, and right away on error.
    zbrush_released(ctx, client)
    try:
        return checked_answer(client.verb(payload, timeout), what)
    except Exception:
        release_now(client)
        raise


def _release_zbrush_later(ctx: NodeContext, session: Session) -> None:
    zbrush_released(ctx, client_for(session, "zbrush"))


def bridge_verb_nodes(
    soft: str,
    prefix: str,
    label: str,
    session_port: Port,
    shelf: int,
    *,
    open_doc: tuple[str, str],
    open_example: str,
    mesh_new: bool,
    save_as_ext: tuple[str, ...],
    save_as_doc: tuple[str, str],
    save_as_example: str,
    copy_param: bool = True,
    discard_param: bool = True,
    import_kinds: list[str] | None = None,
    import_doc: tuple[str, str] = ("", ""),
    import_example: str = "",
) -> None:
    """dcc.<prefix>_{open_scene, save_scene, save_as, import, run_script} for one soft."""
    open_inputs = [dc.EXEC, session_port, port("path", "path", open_doc[0], open_doc[1], open_example)]
    if mesh_new:
        open_inputs.append(
            port(
                "mesh",
                "path",
                "Mesh d'un nouveau projet (ignore path)",
                "Mesh of a new project (path ignored)",
                "$FLUX/PROJ/chair_mod.obj",
            )
        )

    @flow_node(
        f"dcc.{prefix}_open_scene",
        f"{prefix}OpenScene",
        icon="FolderOpen",
        inputs=open_inputs,
        outputs=[dc.THEN, dc.ERR, port("scene", "path", "Projet ouvert", "Opened project")],
        params=[dc.DISCARD] if discard_param else [],
        session=soft,
        live_only=True,
        effect=True,
        destructive=dc.IF_DISCARD if discard_param else None,
        simulate=dc.sim(
            lambda i, p: (
                f"créerait un projet depuis {i.get('mesh')}" if i.get("mesh") else f"ouvrirait {i.get('path')}"
            ),
            lambda i, p: {"scene": str(i.get("path") or "")},
        ),
        shelf=shelf,
        aliases=["ouvrir", "open", "projet", "scene"] + (["nouveau", "mesh"] if mesh_new else []),
        doc_fr=f"Ouvre un projet {label}"
        + (", ou en crée un depuis un mesh" if mesh_new else "")
        + (
            ". Refuse si le projet courant a des modifications non enregistrées, sauf discard_changes."
            if discard_param
            else " (s'ajoute aux projets ouverts, rien n'est remplacé)."
        ),
        doc_en=f"Opens a {label} project"
        + (", or creates one from a mesh" if mesh_new else "")
        + (
            ". Refused when the current project has unsaved changes, unless discard_changes."
            if discard_param
            else " (added to the open projects, nothing is replaced)."
        ),
    )
    def _open(ctx: NodeContext, inputs: Values, params: Values) -> Values:
        mesh = ""
        if mesh_new and inputs.get("mesh") not in (None, ""):
            mesh = dc.path_input(ctx, inputs.get("mesh"), "mesh")
        path = ""
        if not mesh:
            raw = inputs.get("path")
            if raw in (None, ""):
                raise NodeError(f"{prefix}OpenScene : path" + (" ou mesh" if mesh_new else "") + " attendu")
            text = str(raw)
            # A Mari project is a name in its cache, not a path.
            path = text if (soft == "mari" and not text.lower().endswith(".mra")) else dc.path_input(ctx, raw, "path")
        resp = _verb(
            ctx,
            inputs,
            soft,
            {"action": "open", "path": path, "mesh": mesh, "discard": bool(params.get("discard_changes"))},
            f"ouverture {label}",
        )
        return {"scene": str(resp.get("project") or "")}

    @flow_node(
        f"dcc.{prefix}_save_scene",
        f"{prefix}SaveScene",
        icon="Save",
        inputs=[dc.EXEC, session_port],
        outputs=[dc.THEN, dc.ERR, port("path", "path", "Projet enregistré", "Saved project")],
        session=soft,
        live_only=True,
        effect=True,
        simulate=dc.sim(lambda i, p: "sauverait le projet en place", lambda i, p: {"path": ""}),
        shelf=shelf + 1,
        aliases=["enregistrer", "save"],
        doc_fr=f"Enregistre le projet {label} en place.",
        doc_en=f"Saves the {label} project in place.",
    )
    def _save(ctx: NodeContext, inputs: Values, params: Values) -> Values:
        resp = _verb(ctx, inputs, soft, {"action": "save"}, f"enregistrement {label}")
        return {"path": str(resp.get("project") or "")}

    as_params = [dc.INCREMENT, dc.OVERWRITE]
    if copy_param:
        as_params.insert(
            0, dc.flag("copy", "Copie : le projet ouvert garde son nom", "Copy: the open project keeps its name")
        )

    @flow_node(
        f"dcc.{prefix}_save_as",
        f"{prefix}SaveAs",
        icon="SaveAll",
        inputs=[
            dc.EXEC,
            session_port,
            port("path", "path", save_as_doc[0], save_as_doc[1], save_as_example, required=True),
        ],
        outputs=[dc.THEN, dc.ERR, port("path", "path", "Fichier enregistré", "Saved file")],
        params=as_params,
        session=soft,
        live_only=True,
        effect=True,
        destructive=dc.IF_OVERWRITE,
        simulate=dc.sim(
            lambda i, p: f"enregistrerait sous {i.get('path')}", lambda i, p: {"path": str(i.get("path") or "")}, "path"
        ),
        shelf=shelf + 2,
        aliases=["enregistrer sous", "save as", "version", "copie"],
        doc_fr=save_as_doc[0] + " (incrément : version suivante libre).",
        doc_en=save_as_doc[1] + " (increment: next free version).",
    )
    def _save_as(ctx: NodeContext, inputs: Values, params: Values) -> Values:
        path = dc.path_input(ctx, inputs.get("path"), "path")
        if not path.lower().endswith(save_as_ext):
            raise NodeError(f"{prefix}SaveAs : extension attendue {', '.join(save_as_ext)}", code="E_PARAM_INVALID")
        if params.get("increment"):
            path = dc.next_version(path)
        dc.exists_guard(path, bool(params.get("overwrite")))
        resp = _verb(
            ctx,
            inputs,
            soft,
            {"action": "save_as", "path": path, "copy": bool(params.get("copy"))},
            f"enregistrement {label}",
            timeout=4 * 3600.0,
        )
        return {"path": str(resp.get("project") or path)}

    if import_kinds:

        @flow_node(
            f"dcc.{prefix}_import",
            f"{prefix}Import",
            icon="FileInput",
            inputs=[
                dc.EXEC,
                session_port,
                port("path", "path", "Fichier à importer", "File to import", import_example, required=True),
            ],
            outputs=[dc.THEN, dc.ERR],
            params=[
                port(
                    "kind",
                    "str",
                    import_doc[0],
                    import_doc[1],
                    import_kinds[0],
                    default=import_kinds[0],
                    choices=list(import_kinds),
                    wirable=False,
                )
            ],
            session=soft,
            live_only=True,
            effect=True,
            simulate=dc.sim(
                lambda i, p: f"importerait {i.get('path')} ({p.get('kind') or import_kinds[0]})", None, "path"
            ),
            shelf=shelf + 3,
            aliases=["importer", "import", "mesh", "retake"],
            doc_fr=f"Importe un fichier dans {label} : " + import_doc[0] + ".",
            doc_en=f"Imports a file into {label}: " + import_doc[1] + ".",
        )
        def _import(ctx: NodeContext, inputs: Values, params: Values) -> Values:
            path = dc.path_input(ctx, inputs.get("path"), "path")
            if not Path(path).exists():
                raise NodeError(f"fichier introuvable : {path}")
            _verb(
                ctx,
                inputs,
                soft,
                {"action": "import", "kind": str(params.get("kind") or import_kinds[0]), "path": path},
                f"import {label}",
            )
            return {}

    if soft in RUN_SOFTS:
        before = _release_zbrush_later if soft == "zbrush" else None
        dc.run_script_node(soft, prefix, label, session_port, shelf + 4, before=before)


def zbrush_released(ctx: NodeContext, client: Any) -> None:  # noqa: ANN401  <the ZBrush client>
    """ZBrush must never stay frozen: released after the call and at the end of the run."""
    ctx.add_cleanup(lambda: client.release(timeout=2.0))


def release_now(client: Any) -> None:  # noqa: ANN401  <same>
    with contextlib.suppress(Exception):  # the run's cleanup tries again
        client.release(timeout=2.0)
