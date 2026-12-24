"""TOOL page data on the graph side: read and write a collection, start a flow when a record arrives.

"When a message arrives -> Notify" or reminders are then built with the existing nodes. A write
goes to the journal of the user of the run.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import cast

from flux_flows.core.model import Node
from flux_flows.infrastructure.store import FlowStoreError
from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.contract import EXEC_KEY, NodeContext, NodeError, Values
from flux_flows.nodes.registry import flow_node, port
from flux_flows.services import page_data, page_inputs

_PAGE = port("page", "str", "Id de la page TOOL", "TOOL page id", "team", required=True)
_COLL = port(
    "collection", "str", "Id de la collection de la page", "Collection id of the page", "messages", required=True
)
_RECORD = {"rid": "ADAM_18c2_ab12", "text": "Salut", "channel": "general", "_by": "ADAM", "_at": "2026-10-24T10:00:00"}


def _project(ctx: NodeContext, inputs: Values) -> str:
    return str(inputs.get("project") or (ctx.context or {}).get("project") or "")


def _locate(ctx: NodeContext, inputs: Values) -> tuple[Path, page_data.DataSpec, str]:
    page, collection = str(inputs.get("page") or ""), str(inputs.get("collection") or "")
    try:
        return page_data.locate(page, collection, _project(ctx, inputs) or None)
    except (FlowStoreError, ValueError) as exc:
        raise NodeError(str(exc)) from None


# The flow picks its page. One exec output per button, one data output per field,
# copied into params.ports by the editor (same mechanism as FlowCall).
@flow_node(
    "event.page_inputs",
    "InputsPageReader",
    icon="LayoutPanelTop",
    outputs=[
        port("values", "dict", "Tous les champs de la page", "Every field of the page", {"dest_folder": "$FLUX/DAILY"})
    ],
    params=[
        port(
            "page",
            "str",
            "Page TOOL dont les boutons lancent ce flow",
            "TOOL page whose buttons start this flow",
            "daily_render",
            required=True,
            wirable=False,
        )
    ],
    shelf=1,
    aliases=["inputs page reader", "page reader", "bouton", "button", "page", "tool", "start", "depart", "formulaire"],
    doc_fr="Part quand on clique un bouton d'une page TOOL : chaque bouton est une sortie d'execution à relier à "
    "l'exec du node suivant ; chaque champ est une sortie de valeur. "
    "Lance par un autre depart (Horaire, Run), les champs donnent les valeurs par défaut de la page.",
    doc_en="Starts when a TOOL page button is clicked: each button is an exec output to link to the exec of "
    "the next node; each field is a value output. "
    "Started another way (Schedule, Run), the fields give the page defaults.",
)
async def page_event(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    page_id = str(params.get("page") or "")
    page = page_inputs.load_page(page_id, (ctx.context or {}).get("project"))
    if page is None and not params.get("ports"):
        raise NodeError(f"page {page_id or '(vide)'} introuvable")
    node = Node(type=page_inputs.PAGE_NODE, params=dict(params))
    outs = page_inputs.node_outputs(node, page, ctx.payload)
    if not outs.get(EXEC_KEY):
        button = page_inputs.first_button(node)  # editor Run without a click
        if button:
            outs[EXEC_KEY] = button
    return outs


@flow_node(
    "event.page_data",
    "PageData",
    icon="Database",
    outputs=[
        port("then", "exec", "Suite du flow", "Next step"),
        port("record", "dict", "L'enregistrement ajouté ou modifié", "The record added or changed", _RECORD),
        port("user", "str", "Qui l'a écrit", "Who wrote it", "ADAM"),
        port("project", "str", "Projet des données (vide = équipe)", "Project of the data (empty = team)", "MYPROJ"),
    ],
    params=[
        port("page", "str", "Id de la page TOOL", "TOOL page id", "team", required=True, wirable=False),
        port("collection", "str", "Id de la collection", "Collection id", "messages", required=True, wirable=False),
        port(
            "on",
            "str",
            "added (nouveau), changed (modifié) ou any",
            "added, changed or any",
            "added",
            default="added",
            choices=("added", "changed", "any"),
            wirable=False,
        ),
        port(
            "every_s",
            "int",
            "Fréquence de lecture en secondes (min 5)",
            "Read frequency in seconds (min 5)",
            10,
            default=10,
            wirable=False,
        ),
    ],
    shelf=8,
    aliases=["donnees", "message", "page", "data", "nouveau"],
    doc_fr="Part pour chaque enregistrement ajouté (ou modifié) dans une collection d'une page TOOL, quel que "
    "soit le poste qui l'a écrit. La première lecture sert de base.",
    doc_en="Starts for each record added (or changed) in a collection of a TOOL page, whatever the computer "
    "that wrote it. The first read is a baseline.",
)
async def page_data_event(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    p = ctx.payload
    record = p.get("record") or dict(_RECORD)
    return {
        "record": record,
        "user": p.get("user") or record.get("_by") or "",
        "project": p.get("project") or (ctx.context or {}).get("project") or "",
    }


@flow_node(
    "flux.page_data_read",
    "PageDataRead",
    icon="Database",
    inputs=[
        dc.EXEC,
        _PAGE,
        _COLL,
        port("project", "str", "Projet (vide = celui du run)", "Project (empty = the run's)", "MYPROJ"),
    ],
    outputs=[
        dc.THEN,
        dc.ERR,
        port(
            "records",
            "list[dict]",
            "Les enregistrements, du plus ancien au plus récent",
            "The records, oldest first",
            [_RECORD],
        ),
        port("count", "int", "Nombre d'enregistrements", "Number of records", 1),
    ],
    shelf=60,
    aliases=["lire", "donnees", "page", "read", "collection"],
    doc_fr="Lit les enregistrements d'une collection d'une page TOOL (fusion des journaux de tous les auteurs).",
    doc_en="Reads the records of a collection of a TOOL page (every author's journal merged).",
)
async def page_data_read(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    folder, _, _ = await asyncio.to_thread(_locate, ctx, inputs)
    records = (await asyncio.to_thread(page_data.read_records, folder))["records"]
    return {"records": records, "count": len(records)}


def _simulate_write(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    rid = inputs.get("rid")
    if str(params.get("op") or "put") == "del":
        what = f"supprimerait {rid}"
    else:
        what = f"modifierait {rid}" if rid else "ajouterait un enregistrement"
    text = f"{inputs.get('page')}/{inputs.get('collection')} : {what} {inputs.get('fields') or ''}".strip()
    return {"lines": [{"kind": "page_data", "text_fr": text}], "outputs": {"rid": rid or "nouveau"}}


@flow_node(
    "flux.page_data_write",
    "PageDataWrite",
    icon="PenLine",
    inputs=[
        dc.EXEC,
        _PAGE,
        _COLL,
        port("fields", "dict", "Champs à écrire", "Fields to write", {"text": "Rendu fini"}),
        port("rid", "str", "Enregistrement à modifier (vide = un nouveau)", "Record to change (empty = a new one)"),
        port("project", "str", "Projet (vide = celui du run)", "Project (empty = the run's)", "MYPROJ"),
    ],
    outputs=[
        dc.THEN,
        dc.ERR,
        port("rid", "str", "Id de l'enregistrement écrit", "Id of the record written", "ADAM_18c2_ab12"),
    ],
    params=[
        port(
            "op",
            "str",
            "put (ajouter / modifier) ou del (supprimer)",
            "put (add / change) or del (delete)",
            "put",
            default="put",
            choices=("put", "del"),
            wirable=False,
        )
    ],
    effect=True,
    simulate=_simulate_write,
    shelf=61,
    aliases=["ecrire", "poster", "message", "write", "ajouter"],
    doc_fr="Ajoute, modifie ou supprime un enregistrement d'une collection d'une page TOOL (journal de "
    "l'utilisateur du run).",
    doc_en="Adds, changes or deletes a record of a collection of a TOOL page (journal of the run's user).",
)
async def page_data_write(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    folder, spec, _ = await asyncio.to_thread(_locate, ctx, inputs)
    rid = str(inputs.get("rid") or "") or None
    op = str(params.get("op") or "put")
    if op == "del" and not rid:
        raise NodeError("del sans rid : relie l'id de l'enregistrement à supprimer")
    fields: object = inputs.get("fields") or {}
    if not isinstance(fields, dict):
        raise NodeError("fields doit être un dict (ex. JsonValue)")
    change: Values = {"op": op if op == "del" else "put"}
    if rid:
        change["rid"] = rid
    if op != "del":
        change["fields"] = cast("Values", fields)
    user = str((ctx.context or {}).get("user") or "")
    try:
        done = await asyncio.to_thread(page_data.write_ops, folder, spec, [change], user=user)
    except FlowStoreError as exc:
        raise NodeError(str(exc)) from None
    return {"rid": done["rids"][0]}
