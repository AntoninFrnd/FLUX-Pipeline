"""Calling another flow (02_NODES §10). P3.

flow_call runs the called flow inline (engine Run.call_flow: child run with the
same project, user and mode, started at its event.manual, depth 8 at most, a
flow already in the call chain = E_SUBFLOW_CYCLE). Its inputs are the called
flow's interface ids: linked inputs (dynamic ports) or literals in params of the
same name. Its outputs are the values set by the called flow's flow_output nodes
(ids of interface.outputs), plus run_id.
"""

from __future__ import annotations

from flux_flows.nodes.contract import NodeContext, NodeError, Values
from flux_flows.nodes.registry import flow_node, port

FLOW_CALL = "subflow.flow_call"
FLOW_OUTPUT = "subflow.flow_output"
_OWN_PARAMS = ("flow", "version", "timeout_s", "ports")


@flow_node(
    FLOW_CALL,
    "FlowCall",
    icon="Workflow",
    inputs=[port("exec", "exec", required=True)],
    outputs=[
        port("then", "exec"),
        port("on_error", "exec"),
        port("run_id", "str", "Run du flow appelé", "Run of the called flow"),
    ],
    params=[
        port(
            "flow",
            "str",
            "Nom du flow appelé (perso, projet, équipe, livré)",
            "Called flow name (perso, project, team, shipped)",
            "export_caches",
            required=True,
        ),
        port(
            "version",
            "str",
            "current (fichier de travail) ou un numéro de version",
            "current (working file) or a version number",
            "current",
            default="current",
        ),
    ],
    shelf=90,
    aliases=["sous-flow", "appeler", "subflow"],
    doc_fr="Appelle un autre flow : ses paramètres exposes deviennent les entrees, ses FlowOutput les sorties.",
    doc_en="Calls another flow: its exposed parameters become inputs, its FlowOutput nodes the outputs.",
)
async def flow_call(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    name = str(params.get("flow") or "")
    if not name:
        raise NodeError("FlowCall attend `flow`")

    # A linked input wins over the literal typed in the params.
    values: Values = {}
    for key, value in params.items():
        if key not in _OWN_PARAMS:
            values[key] = value
    for key, value in inputs.items():
        if key != "exec" and value is not None:
            values[key] = value
    return await ctx.call_flow(name, params.get("version") or "current", values)


@flow_node(
    FLOW_OUTPUT,
    "FlowOutput",
    icon="LogOut",
    inputs=[
        port("exec", "exec", required=True),
        port("value", "any", "Valeur rendue au flow appelant", "Value given back to the caller", required=True),
    ],
    outputs=[port("then", "exec")],
    params=[
        port(
            "id",
            "str",
            "Quelle sortie de l'interface du flow remplir (menu : les sorties déclarées dans le panneau du flow)",
            "Which flow interface output to fill (menu: the outputs declared in the flow panel)",
            "scene",
            required=True,
        )
    ],
    shelf=91,
    aliases=["sortie", "retour", "output"],
    doc_fr="Rend une valeur au FlowCall qui a appelé ce flow : elle sort sur le port du même nom du FlowCall. "
    "Lance seul, le flow garde la valeur dans son run.",
    doc_en="Gives a value back to the FlowCall that called this flow: it comes out on the FlowCall port of the "
    "same name. Run alone, the flow keeps the value in its run.",
)
async def flow_output(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    ident = str(params.get("id") or "")
    ctx.set_output(ident, inputs.get("value"))
    ctx.log(f"sortie {ident} = {inputs.get('value')!r}")
    return {}
