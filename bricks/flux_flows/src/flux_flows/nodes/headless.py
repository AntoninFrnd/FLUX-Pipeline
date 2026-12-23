"""RunHeadless and Batch (02_NODES §6, P6a): a script in hython / mayapy
without UI. One worker per scene (flux_flows/bridges/headless.py), closed right after:
each launch takes a licence for its duration (W_LICENCE). A dry run starts nothing.
"""

from __future__ import annotations

from typing import cast

from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.common import as_path
from flux_flows.nodes.contract import NodeContext, NodeError, Value, Values
from flux_flows.nodes.registry import flow_node, port

HEADLESS_SOFTS = ("houdini", "maya")
_SOFT = port(
    "soft",
    "str",
    "houdini (hython) ou maya (mayapy)",
    "houdini (hython) or maya (mayapy)",
    "houdini",
    default="houdini",
    choices=HEADLESS_SOFTS,
    wirable=False,
)
_ARGS = port(
    "args", "dict", "Valeurs lisibles par le script dans `args`", "Values the script reads in `args`", {"frame": 1001}
)
_TIMEOUT = port("timeout_s", "float", "Délai maximal par scène (s)", "Maximum delay per scene (s)", 600, default=600)


def _script(ctx: NodeContext, value: Value) -> str:
    path = as_path(ctx, value, "script")
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise NodeError(f"script illisible {path} : {exc}") from None


def run_once(ctx: NodeContext, soft: str, scene: str, code: str, args: Values, timeout: float) -> Values:
    """Start a worker on *scene*, run *code* with ``args``, close it. {"ok", "result", "error", "log"}."""
    from flux_flows.bridges import headless  # noqa: PLC0415  <looked up at the call, tests patch it>

    try:
        session = headless.start_worker(soft, scene, cancelled=ctx.cancelled)
    except Exception as exc:  # noqa: BLE001  <BridgeError and OS errors are the item's error>
        return {"ok": False, "scene": scene, "error": str(exc), "log": ""}
    try:
        resp = session.run(f"args = {dc.literal(args or {})}\n" + code, timeout)
    finally:
        session.close()

    try:
        log = session.log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
    except OSError:
        log = ""
    outcome: Values = {"ok": bool(resp.get("ok")), "scene": scene, "log": log}
    key = "result" if resp.get("ok") else "error"
    outcome[key] = resp.get(key)
    return outcome


def _sim_one(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    soft = str(params.get("soft") or "houdini")
    exe = "hython" if soft == "houdini" else "mayapy"
    scene = inputs.get("scene") or "scène vide"
    text = f"lancerait {exe} {inputs.get('script')} sur {scene} (1 licence)"
    return {"lines": [{"kind": "licence", "text_fr": text}], "outputs": {"result": {}, "log": ""}}


@flow_node(
    "action.run_headless",
    "RunHeadless",
    icon="Terminal",
    inputs=[
        dc.EXEC,
        port(
            "scene",
            "path",
            "Scène ouverte avant le script (vide = scène vide)",
            "Scene opened before the script (empty = empty scene)",
            "$FLUX/PROJ/fx_v004.hip",
        ),
        port(
            "script",
            "path",
            "Script Python ; affecte `result` pour rendre une valeur",
            "Python script; assign `result` to return a value",
            "$FLUX/config/scripts/cache.py",
            required=True,
        ),
    ],
    outputs=[
        dc.THEN,
        dc.ERR,
        port("result", "dict", "Valeur de `result` (dict, sinon {value})", "Value of `result` (dict, else {value})"),
        port("log", "str", "Sortie du logiciel", "Software output"),
    ],
    params=[_SOFT, _ARGS, _TIMEOUT],
    effect=True,
    simulate=_sim_one,
    licence=True,
    shelf=160,
    aliases=["headless", "hython", "mayapy", "batch", "sans interface"],
    doc_fr="Lance un script Python dans hython ou mayapy (sans interface) sur une scène, puis ferme le "
    "process. Une licence du logiciel pendant le script.",
    doc_en="Runs a Python script in hython or mayapy (no UI) on a scene, then closes the process. One "
    "licence of the software during the script.",
)
def run_headless(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    soft = str(params.get("soft") or "houdini")
    if soft not in HEADLESS_SOFTS:
        raise NodeError(f"soft `{soft}` : houdini ou maya")
    scene = dc.path_input(ctx, inputs.get("scene"), "scene", required=False)
    code = _script(ctx, inputs.get("script"))
    timeout = float(params.get("timeout_s") or 600)
    outcome = run_once(ctx, soft, scene, code, params.get("args") or {}, timeout)
    if not outcome["ok"]:
        raise NodeError(f"{soft} headless : {outcome.get('error')}")
    result = outcome.get("result")
    values: Value = cast(Value, result) if isinstance(result, dict) else {"value": result}
    return {"result": values, "log": outcome.get("log") or ""}


def _sim_batch(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    scenes: list[Value] = inputs.get("scenes") or []
    soft = str(params.get("soft") or "houdini")
    exe = "hython" if soft == "houdini" else "mayapy"
    text = f"{len(scenes)} scene(s), {len(scenes)} lancement(s) de {exe} ({inputs.get('script')})"
    return {"lines": [{"kind": "licence", "text_fr": text}], "outputs": {"results": [], "failed": 0}}


@flow_node(
    "action.batch",
    "Batch",
    icon="Layers",
    inputs=[
        dc.EXEC,
        port("scenes", "list[path]", "Scènes à traiter", "Scenes to process", required=True),
        port(
            "script",
            "path",
            "Script Python lance sur chaque scène",
            "Python script run on each scene",
            "$FLUX/config/scripts/cache.py",
            required=True,
        ),
    ],
    outputs=[
        dc.THEN,
        dc.ERR,
        port(
            "results",
            "list[dict]",
            "Un résultat par scène : scène, ok, result / error",
            "One result per scene: scene, ok, result / error",
        ),
        port("failed", "int", "Scènes en échec", "Failed scenes", 0),
    ],
    params=[
        _SOFT,
        _ARGS,
        _TIMEOUT,
        port(
            "on_item_error",
            "str",
            "stop : s'arrête à la première erreur ; continue : passe à la suite",
            "stop: stops at the first error; continue: goes on",
            "stop",
            default="stop",
            choices=("stop", "continue"),
            wirable=False,
        ),
        port(
            "mode",
            "str",
            "séquentiel (parallèle : V2)",
            "sequential (parallel: V2)",
            "sequential",
            default="sequential",
            choices=("sequential",),
            wirable=False,
        ),
    ],
    effect=True,
    simulate=_sim_batch,
    licence=True,
    shelf=161,
    aliases=["batch", "lot", "scenes", "headless", "hython", "mayapy"],
    doc_fr="Lance le même script sur une liste de scènes, une après l'autre, chacune dans son process hython / "
    "mayapy ; s'arrête à la première erreur ou continue.",
    doc_en="Runs the same script on a list of scenes, one after the other, each in its own hython / mayapy "
    "process; stops at the first error or goes on.",
)
def batch(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    soft = str(params.get("soft") or "houdini")
    if soft not in HEADLESS_SOFTS:
        raise NodeError(f"soft `{soft}` : houdini ou maya")
    raw: Value = inputs.get("scenes") or list[Value]()
    if not isinstance(raw, list):
        raise NodeError("scènes : liste de chemins attendue")

    code = _script(ctx, inputs.get("script"))
    results: list[Values] = []
    failed = 0
    for value in cast("list[Value]", raw):
        if ctx.cancelled.is_set():
            raise NodeError("annule")
        scene = dc.path_input(ctx, value, "scene")
        timeout = float(params.get("timeout_s") or 600)
        outcome = run_once(ctx, soft, scene, code, params.get("args") or {}, timeout)
        outcome.pop("log", None)
        results.append(outcome)

        if outcome["ok"]:
            ctx.log(f"{scene} : ok", "info")
            continue
        failed += 1
        ctx.log(f"{scene} : {outcome.get('error')}", "error")
        if params.get("on_item_error", "stop") != "continue":
            raise NodeError(f"{scene} : {outcome.get('error')} (arrêt à la première erreur)")
    return {"results": results, "failed": failed}
