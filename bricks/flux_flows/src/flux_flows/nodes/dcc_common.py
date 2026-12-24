"""What every DCC node shares (02_NODES §8): ports, session access, dry run and the Instance node.

A dry run never starts a soft nor a worker (01 §5): an Instance without an open instance gives
a null session and the DCC nodes behind it are skipped; an open live instance serves the
readers, never the effects. No farm mode here: farm work goes through the Dispatcher nodes
(ADR 0067).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, ParamSpec, TypeVar, cast

from flux_flows.bridges import headless, session, softs
from flux_flows.bridges.primitives import BridgeError
from flux_flows.core.patterns import PatternError, mask
from flux_flows.nodes.common import as_path
from flux_flows.nodes.contract import NodeContext, NodeError, Value, Values, text_of
from flux_flows.nodes.registry import Port, flow_node, port

EXEC = port("exec", "exec", required=True)
EXEC_OPT = port(
    "exec",
    "exec",
    "Optionnel : relié, la lecture se fait à cet endroit du flow",
    "Optional: linked, the read runs at this point of the flow",
)
THEN = port("then", "exec")
THEN_OPT = port("then", "exec", "Suite (si exec est relié)", "Next step (when exec is linked)")
ERR = port("on_error", "exec")
SKIPPED_FR = "sauté (essai à blanc) : aucune instance ouverte"


def flag(name: str, doc_fr: str, doc_en: str) -> Port:
    """An off-by-default checkbox that is set on the node, never linked."""
    return port(name, "bool", doc_fr, doc_en, False, default=False, wirable=False)


OVERWRITE = flag("overwrite", "Écraser un fichier existant", "Overwrite an existing file")
DISCARD = flag("discard_changes", "Perdre les modifications non enregistrées", "Drop unsaved changes")
INCREMENT = flag("increment", "Ajoute _vNNN (version suivante libre)", "Adds _vNNN (next free version)")
# The ``destructive`` condition of the nodes that carry one of those two boxes.
IF_OVERWRITE = {"param": "overwrite", "equals": True}
IF_DISCARD = {"param": "discard_changes", "equals": True}

PICK_LABELS = {
    "active": ("Instance active (choisie dans FLUX)", "Active instance (chosen in FLUX)"),
    "scene": ("Celle qui a la scène ouverte", "The one with the scene open"),
    "pid": ("Par process (pid)", "By process (pid)"),
}

Simulation = Callable[[NodeContext, Values, Values], Values]
Arguments = ParamSpec("Arguments")
Result = TypeVar("Result")


def session_port(soft: str, label: str) -> Port:
    return port(
        "session",
        f"session[{soft}]",
        f"Session {label} (node {label}Instance)",
        f"{label} session ({label}Instance node)",
        required=True,
    )


def need_session(ctx: NodeContext, inputs: Values) -> session.Session:
    found = inputs.get("session")
    if found is None:
        dry_note = " (essai à blanc)" if ctx.dry else ""
        raise NodeError("Pas de session : l'Instance n'a rien ouvert" + dry_note)
    if not isinstance(found, session.Session):
        raise NodeError("`session` n'est pas une session de logiciel (relie un node Instance)")
    return found


def call(target: session.Session, code: str, timeout: float = 600.0) -> Value:
    """The ``result`` of *code* run in the soft; its failure is the node's message."""
    try:
        return target.call(code, timeout)
    except BridgeError as exc:
        raise NodeError(str(exc)) from None


def bridge(fn: Callable[Arguments, Result], *args: Arguments.args, **kwargs: Arguments.kwargs) -> Result:
    """A primitive or session call whose failure becomes the node's message."""
    try:
        return fn(*args, **kwargs)
    except (BridgeError, ValueError) as exc:
        raise NodeError(str(exc)) from None


def skip_read(ctx: NodeContext, inputs: Values, empty: Values) -> Values | None:
    """The logged empty outputs of a dry run without a session, else None: the reader runs."""
    if inputs.get("session") is None and ctx.dry:
        ctx.log(SKIPPED_FR)
        return dict(empty)
    return None


def sim(
    text: Callable[[Values, Values], str],
    outputs: Callable[[Values, Values], Values] | None = None,
    path_key: str | None = None,
) -> Simulation:
    """simulate() of an effect DCC node: "saute" without a session, else *text*."""

    def simulate(_ctx: NodeContext, inputs: Values, params: Values) -> Values:
        simulated = outputs(inputs, params) if outputs else {}
        if inputs.get("session") is None:
            return {"lines": [{"kind": "skip", "text_fr": SKIPPED_FR}], "outputs": simulated}

        line = {"kind": "dcc", "text_fr": text(inputs, params)}
        if path_key and inputs.get(path_key):
            line["path"] = str(inputs.get(path_key))
        return {"lines": [line], "outputs": simulated}

    return simulate


def literal(value: Value) -> str:
    """A Python literal for code sent to a soft (JSON round trip: str, numbers, lists, dicts)."""
    return f"__import__('json').loads({json.dumps(json.dumps(value))})"


def text_param(_ctx: NodeContext, value: Value, what: str, required: bool = True) -> str:
    text = text_of(value)
    if required and not text:
        raise NodeError(f"`{what}` vide")
    return text


def path_input(ctx: NodeContext, value: Value, what: str = "chemin", required: bool = True) -> str:
    """A path for the soft (forward slashes), $FLUX resolved on this workstation."""
    if value in (None, "") and not required:
        return ""
    return str(as_path(ctx, value, what)).replace("\\", "/")


def exists_guard(path: str, overwrite: bool) -> None:
    if Path(path).exists() and not overwrite:
        raise NodeError(f"{path} existe déjà : coche overwrite pour l'écraser")


def next_version(path: str) -> str:
    """``<stem>_vNNN<ext>``: the next free version in the folder of *path*."""
    target = Path(path)
    stem = re.sub(r"_v\d+$", "", target.stem)

    taken = [0]
    for sibling in target.parent.glob(f"{stem}_v*{target.suffix}"):
        match = re.match(rf"^{re.escape(stem)}_v(\d+)$", sibling.stem)
        if match:
            taken.append(int(match.group(1)))

    name = f"{stem}_v{max(taken) + 1:03d}{target.suffix}"
    return str(target.with_name(name)).replace("\\", "/")


def frame_range(value: Value) -> tuple[int, int, int] | None:
    """'1001-1050', '1001 1050 2', [1001, 1050] -> (start, end, step); empty = None."""
    if value in (None, "", []):
        return None
    if isinstance(value, (list, tuple)):
        parts = list(cast("list[Value]", value))
    else:
        parts = str(value).replace("-", " ").replace(",", " ").split()

    invalid = f"frame_range invalide `{value}` (ex. 1001-1050)"
    try:
        numbers: list[int] = []
        for part in parts:
            number = float(part)
            numbers.append(int(number))
    except (TypeError, ValueError):
        raise NodeError(invalid) from None
    if len(numbers) == 2:
        numbers.append(1)
    if len(numbers) != 3 or numbers[2] == 0:
        raise NodeError(invalid)
    return numbers[0], numbers[1], numbers[2]


def texts(values: Value) -> list[str]:
    """A list answered by a soft, as texts; [] for none."""
    return [str(value) for value in cast("list[Value]", values or [])]


def name_mask(pattern: str, names: list[str]) -> list[bool]:
    """Which *names* pass the pattern. Case matters: it does in every soft."""
    try:
        return mask(pattern, names, case_sensitive=True)
    except PatternError as exc:
        raise NodeError(f"motif invalide : {exc.message}", code="E_PARAM_INVALID") from None


def run_script_node(
    soft: str,
    prefix: str,
    label: str,
    soft_session: Port,
    shelf: int,
    before: Callable[[NodeContext, session.Session], None] | None = None,
) -> None:
    """Register dcc.<prefix>_run_script. *before* runs first (ZBrush: release it at the end of the run)."""

    def simulate(_ctx: NodeContext, inputs: Values, _params: Values) -> Values:
        shown = str(inputs.get("script") or inputs.get("code") or "")[:200]
        line = SKIPPED_FR if inputs.get("session") is None else f"n'exécute pas : {shown}"
        return {"lines": [{"kind": "dcc", "text_fr": line}], "outputs": {"result": None, "log": ""}}

    def body(ctx: NodeContext, inputs: Values, params: Values) -> Values:
        target = need_session(ctx, inputs)
        if before is not None:
            before(ctx, target)
        response = target.run(script_code(ctx, inputs), float(params.get("timeout_s") or 600))
        if not response.get("ok"):
            raise NodeError(str(response.get("error") or "le script a échoué"))
        return {"result": response.get("result"), "log": str(response.get("trace") or "")}

    flow_node(
        f"dcc.{prefix}_run_script",
        f"{prefix}RunScript",
        icon="FileCode",
        inputs=[
            EXEC,
            soft_session,
            port("script", "path", "Fichier .py à exécuter", "Python file to run", "$FLUX/config/scripts/cleanup.py"),
            port(
                "code",
                "str",
                "Code Python (si pas de script) ; affecte `result` pour rendre une valeur",
                "Python code (when no script); assign `result` to return a value",
                "result = len(hou.selectedNodes())",
            ),
            port(
                "args",
                "dict",
                "Valeurs lisibles par le code dans `args`",
                "Values the code reads in `args`",
                {"frame": 1001},
            ),
        ],
        outputs=[
            THEN,
            ERR,
            port("result", "any", "Valeur de `result`", "Value of `result`"),
            port("log", "str", "Journal", "Log"),
        ],
        params=[port("timeout_s", "float", "Délai maximal (s)", "Maximum delay (s)", 600, default=600)],
        session=soft,
        effect=True,
        destructive=True,
        simulate=simulate,
        shelf=shelf,
        aliases=["script", "python", "code", "executer"],
        doc_fr=f"Exécute du Python dans {label} (fichier ou code) ; `args` donne des valeurs au code, `result` "
        "rend une valeur. Code libre : destructif par prudence.",
        doc_en=f"Runs Python in {label} (file or code); `args` gives values to the code, `result` returns "
        "a value. Free code: destructive by caution.",
    )(body)


def instance_node(soft: str, *, icon: str, shelf: int, headless: bool = True) -> None:
    """Register session.<prefix>_instance_core: the Python core of the <Soft>Instance node,
    which is the locked subflow around it."""
    spec = softs.get(soft)
    label = spec.label.replace(" ", "")
    modes = session.MODES if headless else tuple(mode for mode in session.MODES if mode != "headless")

    def body(ctx: NodeContext, inputs: Values, params: Values) -> Values:
        return instance_body(ctx, inputs, params, spec, modes)

    def simulate(ctx: NodeContext, inputs: Values, params: Values) -> Values:
        return instance_simulate(ctx, inputs, params, spec)

    inputs = [
        EXEC,
        port(
            "scene",
            "path",
            "Scène : ouverte au lancement, ou cherchée avec pick scène",
            "Scene: opened at start, or looked for with pick scene",
            "$FLUX/PROJ/shot010_v003",
        ),
    ]
    if headless:
        template = port(
            "template",
            "path",
            "Headless : scène de départ si pas de scène",
            "Headless: starting scene when no scene",
            "$FLUX/config/templates/lookdev.hip",
        )
        inputs.append(template)

    # The core leaf of the shipped locked subflow shipped/dcc/<soft>/<prefix>_instance.flow.yml
    # (node_type session.<prefix>_instance, dcc_nodes.py): hidden from Tab / Shelf.
    flow_node(
        f"session.{spec.prefix}_instance_core",
        f"{label}InstanceCore",
        icon=icon,
        internal=True,
        inputs=inputs,
        outputs=[
            THEN,
            ERR,
            port("session", f"session[{spec.soft}]", f"Session {spec.label}", f"{spec.label} session"),
            port("scene", "path", "Scène ouverte", "Open scene"),
            port("version", "str", "Version du logiciel", "Software version"),
            port(
                "state",
                "str",
                "live, headless, ou skipped en essai à blanc",
                "live, headless, or skipped in a dry run",
                "live",
            ),
        ],
        params=[
            port(
                "mode",
                "str",
                "live_connect_or_open : se connecte, sinon ouvre ; live_connect_only ; "
                "headless : sans interface (licence)",
                "live_connect_or_open: connect, else open; live_connect_only; headless: no UI (licence)",
                "live_connect_or_open",
                default="live_connect_or_open",
                choices=modes,
                wirable=False,
                labels=mode_labels(spec, modes),
            ),
            port(
                "pick",
                "str",
                "Quelle instance : active (choisie dans FLUX), scène, pid",
                "Which instance: active (chosen in FLUX), scene, pid",
                "active",
                default="active",
                choices=session.PICKS,
                wirable=False,
                labels=PICK_LABELS,
            ),
            port("pid", "int", "Process vise (pick pid)", "Target process (pick pid)", 12345),
            port(
                "wait_s",
                "float",
                "Attente du bridge après ouverture (s)",
                "Wait for the bridge after opening (s)",
                60,
                default=60,
            ),
        ],
        shelf=shelf,
        aliases=["session", "instance", spec.soft, spec.label.lower(), "connecter", "ouvrir"],
        effect=True,
        simulate=simulate,
        licence={"param": "mode", "equals": "headless"} if headless else None,
        doc_fr=f"Session {spec.label} : se connecte à l'instance ouverte (choisie dans FLUX, par scène ou "
        f"par process), sinon ouvre {spec.label} et attend son bridge ; en headless, lance "
        f"{spec.headless or 'un worker'} sans interface (une licence pour tout le run, fermé à la fin).",
        doc_en=f"{spec.label} session: connects to the open instance (chosen in FLUX, by scene or by "
        f"process), else opens {spec.label} and waits for its bridge; headless starts "
        f"{spec.headless or 'a worker'} without UI (one licence for the whole run, closed at the end).",
    )(body)


def instance_body(ctx: NodeContext, inputs: Values, params: Values, spec: softs.Soft, modes: tuple[str, ...]) -> Values:
    """Run of an Instance core, shipped softs and extension bridges alike."""
    mode = str(params.get("mode") or "live_connect_or_open")
    if mode == "farm":
        raise NodeError(
            "Le mode farm n'existe plus : pour envoyer du travail sur la farm, utilise les nodes Dispatcher "
            "(Submit, RenderShot)",
            code="E_PARAM_INVALID",
        )
    if mode not in modes:
        raise NodeError(f"mode inconnu `{mode}` ({', '.join(modes)})")

    scene = path_input(ctx, inputs.get("scene"), "scene", required=False)
    if mode == "headless":
        template = path_input(ctx, inputs.get("template"), "template", required=False)
        opened = bridge(headless.start_worker, spec.soft, scene or template, cancelled=ctx.cancelled)
        ctx.add_cleanup(opened.close)
        ctx.log(f"{spec.headless} lancé (pid {opened.pid}) : une licence {spec.label} pour la durée du run")
        state = "headless"
    else:
        opened = bridge(
            session.connect_live,
            spec.soft,
            mode=mode,
            pick=str(params.get("pick") or "active"),
            scene=scene,
            pid=params.get("pid"),
            wait_s=float(params.get("wait_s") or 60),
            cancelled=ctx.cancelled,
            log=ctx.log,
        )
        state = "live"
    return {"session": opened, "scene": opened.scene, "version": opened.version, "state": state}


def instance_simulate(ctx: NodeContext, inputs: Values, params: Values, spec: softs.Soft) -> Values:
    """Dry run of an Instance core: never opens a soft, connects to an open one for the readers."""
    mode = str(params.get("mode") or "live_connect_or_open")
    scene = path_input(ctx, inputs.get("scene"), "scene", required=False)
    skipped = {"session": None, "scene": scene, "version": "", "state": "skipped"}
    if mode == "headless":
        text = f"lancerait {spec.headless} (1 licence {spec.label}), sauté en essai à blanc"
        return {"lines": [{"kind": "licence", "text_fr": text}], "outputs": skipped}

    why = ""
    found: dict[str, Any] | None = None
    try:
        found = session.find_instance(
            spec.soft, pick=str(params.get("pick") or "active"), scene=scene, pid=params.get("pid")
        )
    except Exception as exc:  # noqa: BLE001  <a dry run reports, never fails on a scan>
        why = str(exc)

    if found is not None:
        try:
            live = session.live_session(spec.soft, found.get("port"), found.get("pid"))
            live.scene = session.scene_of(spec.soft, live.port) if live.port else ""
            text = f"se connecterait a {live.label} (lectures seulement en essai à blanc)"
            outputs = {"session": live, "scene": live.scene, "version": "", "state": "live"}
            return {"lines": [{"kind": "dcc", "text_fr": text}], "outputs": outputs}
        except Exception as exc:  # noqa: BLE001  <same>
            why = str(exc)

    if mode == "live_connect_only":
        text = f"aucune instance {spec.label} : le run échouerait (live_connect_only)"
    else:
        opened_with = f" avec {scene}" if scene else ""
        text = f"ouvrirait {spec.label}{opened_with}, sauté en essai à blanc"
    if why:
        text += f" ({why})"
    return {"lines": [{"kind": "dcc", "text_fr": text, "path": scene or None}], "outputs": skipped}


def mode_labels(spec: softs.Soft, modes: tuple[str, ...]) -> dict[str, tuple[str, str]]:
    """Readable menu entries of the Instance modes."""
    worker = spec.headless or "worker"
    labels = {
        "live_connect_or_open": ("Se connecter ou ouvrir (défaut)", "Connect or open (default)"),
        "live_connect_only": ("Se connecter seulement", "Connect only"),
        "headless": (f"Sans interface ({worker}, 1 licence)", f"No UI ({worker}, 1 licence)"),
    }
    return {mode: labels[mode] for mode in modes if mode in labels}


def script_code(ctx: NodeContext, inputs: Values) -> str:
    code = inputs.get("code")
    if inputs.get("script") not in (None, ""):
        script = as_path(ctx, inputs.get("script"), "script")
        try:
            code = script.read_text(encoding="utf-8")
        except OSError as exc:
            raise NodeError(f"script illisible {script} : {exc}") from None
    code = str(code or "")
    if not code.strip():
        raise NodeError("RunScript attend `code` ou `script`")

    args: object = inputs.get("args") or {}
    if not isinstance(args, dict):
        raise NodeError("args : dictionnaire attendu")
    return f"args = {literal(cast(Values, args))}\n" + code
