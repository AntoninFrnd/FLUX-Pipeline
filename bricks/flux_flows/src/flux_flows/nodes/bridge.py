"""Transport nodes (02_NODES §9): thin nodes over bridges/primitives.py.

They are the leaves of the shipped DCC subflows and the building blocks of an extension bridge;
the protocol stays in the primitive. A call sends something to a DCC, so it is an effect
(simulated in a dry run, which never starts a soft); ScanPorts and BridgePing only read.
"""

from __future__ import annotations

import json
from typing import cast

from flux_flows.bridges import primitives
from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.common import as_path
from flux_flows.nodes.contract import NodeContext, NodeError, Value, Values
from flux_flows.nodes.registry import flow_node, port

_SOFT = port(
    "soft",
    "str",
    "Logiciel : maya, houdini, nuke, painter, designer, marvelous, zbrush, mari",
    "Software: maya, houdini, nuke, painter, designer, marvelous, zbrush, mari",
    "houdini",
    required=True,
)
_PORT = port(
    "port", "int", "Port du bridge (vide = port de base du logiciel)", "Bridge port (empty = base port)", 48884
)
_TIMEOUT = port("timeout_s", "float", "Délai maximal en secondes", "Maximum delay in seconds", 60, default=60)


def _port(value: Value) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        raise NodeError(f"port invalide `{value}`") from None


def _sim_send(what: str) -> dc.Simulation:
    def simulate(_ctx: NodeContext, inputs: Values, _params: Values) -> Values:
        payload = inputs.get("payload") or inputs.get("body") or inputs.get("code") or inputs.get("args")
        text = f"enverrait {what} : {str(payload)[:160]}"
        return {"lines": [{"kind": "bridge", "text_fr": text}], "outputs": {"response": {}, "result": None}}

    return simulate


@flow_node(
    "bridge.scan_ports",
    "ScanPorts",
    icon="Radar",
    inputs=[dc.EXEC_OPT, _SOFT],
    outputs=[
        dc.THEN_OPT,
        port(
            "instances",
            "list[dict]",
            "Instances ouvertes : id, port, pid, scene, version",
            "Open instances: id, port, pid, scene, version",
        ),
        port("count", "int", "Nombre d'instances", "Number of instances", 1),
    ],
    shelf=150,
    aliases=["instances", "ports", "scan", "logiciels ouverts"],
    doc_fr="Liste les instances ouvertes d'un logiciel sur ce poste (ports de son bridge). Lecture.",
    doc_en="Lists the open instances of a software on this workstation (its bridge ports). Read only.",
)
def scan_ports(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    found = dc.bridge(primitives.scan_ports, str(inputs.get("soft") or ""))
    return {"instances": found, "count": len(found)}


def _sim_launch(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    scene = inputs.get("scene")
    text = f"lancerait {inputs.get('soft')}" + (f" avec {scene}" if scene else "")
    line = {"kind": "launch", "text_fr": text, "path": str(scene) if scene else None}
    return {"lines": [line], "outputs": {"launched": False}}


@flow_node(
    "bridge.launch",
    "Launch",
    icon="Rocket",
    inputs=[
        dc.EXEC,
        _SOFT,
        port("scene", "path", "Scène à ouvrir (optionnel)", "Scene to open (optional)", "$FLUX/PROJ/shot010_v003.hip"),
    ],
    outputs=[dc.THEN, dc.ERR, port("launched", "bool", "Vrai si le logiciel a démarré", "True when started", True)],
    effect=True,
    simulate=_sim_launch,
    shelf=151,
    aliases=["lancer", "ouvrir logiciel", "start"],
    doc_fr="Lance un logiciel détaché de FLUX (fermer FLUX ne le ferme pas), avec une scène si donnée.",
    doc_en="Starts a software detached from FLUX (closing FLUX does not close it), with a scene if given.",
)
def launch(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    scene = inputs.get("scene")
    if scene:
        scene = str(as_path(ctx, scene, "scene"))
    started = dc.bridge(primitives.launch, str(inputs.get("soft") or ""), scene)
    if not started:
        raise NodeError(f"{inputs.get('soft')} : executable introuvable (Paramètres > Logiciels)")
    ctx.log(f"{inputs.get('soft')} lance" + (f" sur {scene}" if scene else ""))
    return {"launched": True}


def _sim_wait(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    text = f"attendrait le bridge {inputs.get('soft')} (sauté en essai à blanc)"
    return {
        "lines": [{"kind": "skip", "text_fr": text}],
        "outputs": {"version": "", "port": _port(inputs.get("port")) or 0},
    }


@flow_node(
    "bridge.wait_ready",
    "WaitReady",
    icon="HeartPulse",
    inputs=[dc.EXEC, _SOFT, _PORT],
    outputs=[
        dc.THEN,
        dc.ERR,
        port("version", "str", "Version du logiciel", "Software version", "20.5.410"),
        port("port", "int", "Port qui a répondu", "Port that answered", 48884),
    ],
    params=[
        _TIMEOUT,
        port("poll_s", "float", "Premier intervalle entre deux pings", "First delay between pings", 1, default=1),
    ],
    effect=True,
    simulate=_sim_wait,
    shelf=152,
    aliases=["attendre", "pret", "ready"],
    doc_fr="Attend que le bridge du logiciel réponde (ping de plus en plus espace) ; sans port, le premier "
    "port de sa plage qui répond.",
    doc_en="Waits until the software bridge answers (pings further and further apart); without a port, the "
    "first port of its range that answers.",
)
def wait_ready(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    got = dc.bridge(
        primitives.wait_ready,
        str(inputs.get("soft") or ""),
        _port(inputs.get("port")),
        timeout=float(params.get("timeout_s") or 60),
        poll=float(params.get("poll_s") or 1),
        cancelled=ctx.cancelled,
        any_port=inputs.get("port") in (None, ""),
    )
    return {"version": got.get("version") or "", "port": got.get("port")}


@flow_node(
    "bridge.ping",
    "BridgePing",
    icon="HeartPulse",
    inputs=[dc.EXEC_OPT, _SOFT, _PORT],
    outputs=[
        dc.THEN_OPT,
        port("ok", "bool", "Vrai si le bridge répond", "True when the bridge answers", True),
        port("version", "str", "Version du logiciel", "Software version", "2024.2"),
    ],
    shelf=153,
    aliases=["ping", "connecte", "alive"],
    doc_fr="Le bridge du logiciel répond-il ? Lecture, ne leve pas d'erreur (ok faux).",
    doc_en="Does the software bridge answer? Read only, never fails (ok false).",
)
def bridge_ping(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    got = dc.bridge(primitives.ping, str(inputs.get("soft") or ""), _port(inputs.get("port")))
    return {"ok": bool(got.get("ok")), "version": got.get("version") or ""}


@flow_node(
    "bridge.tcp_json_call",
    "TcpJsonCall",
    icon="Cable",
    inputs=[
        dc.EXEC,
        port("payload", "dict", "Requête JSON (une ligne)", "JSON request (one line)", {"cmd": "ping"}, required=True),
    ],
    outputs=[dc.THEN, dc.ERR, port("response", "dict", "Réponse JSON", "JSON answer", {"ok": True})],
    params=[
        port("host", "str", "Hote", "Host", "127.0.0.1", default="127.0.0.1"),
        port("port", "int", "Port du bridge", "Bridge port", 7020, required=True),
        _TIMEOUT,
    ],
    effect=True,
    simulate=_sim_send("la requête TCP"),
    shelf=154,
    aliases=["tcp", "json", "socket"],
    doc_fr="Envoie une requête JSON (une ligne) à un bridge TCP et rend sa réponse.",
    doc_en="Sends a one line JSON request to a TCP bridge and returns its answer.",
)
def tcp_json_call(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    payload = inputs.get("payload")
    if not isinstance(payload, dict):
        raise NodeError("payload : dictionnaire attendu")
    return {
        "response": dc.bridge(
            primitives.tcp_json_call,
            cast("int", _port(params.get("port"))),
            cast("Values", payload),
            host=str(params.get("host") or "127.0.0.1"),
            timeout=float(params.get("timeout_s") or 60),
        )
    }


@flow_node(
    "bridge.http_call",
    "HttpCall",
    icon="Globe",
    inputs=[dc.EXEC, port("body", "dict", "Corps JSON (POST)", "JSON body (POST)", {"code": "result = hou.frame()"})],
    outputs=[dc.THEN, dc.ERR, port("response", "dict", "Réponse JSON", "JSON answer", {"ok": True})],
    params=[
        port("port", "int", "Port HTTP", "HTTP port", 48884, required=True),
        port("path", "str", "Chemin (/run, /state, /ping)", "Path (/run, /state, /ping)", "/run", required=True),
        port("method", "str", "GET ou POST", "GET or POST", "POST", default="POST", choices=("POST", "GET")),
        _TIMEOUT,
    ],
    effect=True,
    simulate=_sim_send("la requête HTTP"),
    shelf=155,
    aliases=["http", "houdini", "rest"],
    doc_fr="Requête HTTP JSON vers un bridge façon Houdini (127.0.0.1).",
    doc_en="JSON HTTP request to a Houdini style bridge (127.0.0.1).",
)
def http_call(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    return {
        "response": dc.bridge(
            primitives.http_call,
            cast("int", _port(params.get("port"))),
            str(params.get("path") or ""),
            inputs.get("body") or {},
            method=str(params.get("method") or "POST"),
            timeout=float(params.get("timeout_s") or 60),
        )
    }


@flow_node(
    "bridge.command_port_call",
    "CommandPortCall",
    icon="SquareTerminal",
    inputs=[
        dc.EXEC,
        port("code", "str", "Code Python envoyé à Maya", "Python code sent to Maya", "cmds.ls(sl=True)", required=True),
    ],
    outputs=[dc.THEN, dc.ERR, port("response", "str", "Réponse brute du commandPort", "Raw commandPort answer")],
    params=[port("port", "int", "Port du commandPort", "commandPort port", 7001, required=True), _TIMEOUT],
    effect=True,
    simulate=_sim_send("le code"),
    shelf=156,
    aliases=["maya", "commandport", "mel"],
    doc_fr="Envoie du code Python au commandPort de Maya et rend la réponse brute.",
    doc_en="Sends Python code to the Maya commandPort and returns the raw answer.",
)
def command_port_call(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    return {
        "response": dc.bridge(
            primitives.command_port_call,
            cast("int", _port(params.get("port"))),
            str(inputs.get("code") or ""),
            timeout=float(params.get("timeout_s") or 60),
        )
    }


@flow_node(
    "bridge.file_mailbox_call",
    "FileMailboxCall",
    icon="Mailbox",
    inputs=[dc.EXEC, port("payload", "dict", "Requête JSON", "JSON request", {"action": "info"}, required=True)],
    outputs=[dc.THEN, dc.ERR, port("response", "dict", "Réponse JSON", "JSON answer", {"ok": True})],
    params=[
        port("mailbox_dir", "dir", "Dossier de la boite (vide = Marvelous)", "Mailbox folder (empty = Marvelous)", ""),
        _TIMEOUT,
    ],
    effect=True,
    simulate=_sim_send("la requête par fichiers"),
    shelf=157,
    aliases=["marvelous", "fichiers", "mailbox", "boite"],
    doc_fr="Envoie une requête par une boîte à fichiers (protocole Marvelous) et attend la réponse.",
    doc_en="Sends a request through a file mailbox (Marvelous protocol) and waits for the answer.",
)
def file_mailbox_call(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    payload = inputs.get("payload")
    if not isinstance(payload, dict):
        raise NodeError("payload : dictionnaire attendu")
    return {
        "response": dc.bridge(
            primitives.file_mailbox_call,
            cast("Values", payload),
            mailbox_dir=params.get("mailbox_dir") or None,
            timeout=float(params.get("timeout_s") or 60),
        )
    }


@flow_node(
    "bridge.com_call",
    "ComCall",
    icon="Component",
    inputs=[dc.EXEC, port("args", "dict", "Arguments nommés de la méthode", "Named arguments of the method", {})],
    outputs=[dc.THEN, dc.ERR, port("result", "any", "Valeur rendue", "Returned value")],
    params=[
        port(
            "prog_id", "str", "Objet COM (Photoshop.Application)", "COM object", "Photoshop.Application", required=True
        ),
        port("method", "str", "Méthode ou propriété", "Method or property", "Version", required=True),
    ],
    effect=True,
    simulate=_sim_send("l'appel COM"),
    shelf=158,
    aliases=["com", "photoshop", "windows"],
    doc_fr="Appelle une méthode d'une application Windows déjà ouverte par COM (ne la lance jamais).",
    doc_en="Calls a method of an already open Windows application through COM (never starts it).",
)
def com_call(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    result = dc.bridge(
        primitives.com_call, str(params.get("prog_id") or ""), str(params.get("method") or ""), inputs.get("args") or {}
    )
    try:
        json.dumps(result)
    except (TypeError, ValueError):
        result = str(result)
    return {"result": result}
