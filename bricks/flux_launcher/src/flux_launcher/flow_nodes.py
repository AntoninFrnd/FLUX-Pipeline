"""Flows node pack of the launcher (ADR 0100 point 2): Run opens a file in its software, detached from FLUX.

Flows loads this module when the host names it (``registry.use_packs``). The software is chosen from the
file extension, or by the ``soft`` param.

Which exe a key starts, and how, is the pipe's business: the host plugs a launch function with
``use_launcher`` (the FLUX backend: the exe paths of the user settings, its startup scripts and the Unreal
host project). Alone, the pack starts what the brick detects on this machine, without startup scripts.
This is the only module of the brick that imports Flows: the node registry, the node contract and the path
reading of the node values. The node id stays ``action.run`` (saved flows keep working).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from flux_flows.nodes.common import as_path
from flux_flows.nodes.contract import NodeContext, NodeError
from flux_flows.nodes.registry import flow_node, port

from flux_launcher.core.ports import NO_EMPTY_SCENE_START, NoCustomPaths, no_default_scene
from flux_launcher.infrastructure.detached_process import start_detached
from flux_launcher.services.detection import Detector
from flux_launcher.services.launching import Launcher

ERROR_INVALID = "E_PARAM_INVALID"

# Scene extension -> launcher key.
RUN_EXTENSIONS: dict[str, str] = {
    ".ma": "maya",
    ".mb": "maya",
    ".hip": "houdini",
    ".hipnc": "houdini",
    ".hiplc": "houdini",
    ".nk": "nuke",
    ".nknc": "nuke",
    ".spp": "substance_painter",
    ".sbs": "substance_designer",
    ".zpr": "zbrush",
    ".ztl": "zbrush",
    ".zprj": "marvelous",
    ".zpac": "marvelous",
    ".psd": "photoshop",
    ".uproject": "unreal",
    ".blend": "blender",
}

# Soft ids of the Flows params (02_NODES §1) -> launcher keys.
RUN_SOFTS: dict[str, str] = {
    "maya": "maya",
    "houdini": "houdini",
    "nuke": "nuke",
    "painter": "substance_painter",
    "substance_painter": "substance_painter",
    "designer": "substance_designer",
    "substance_designer": "substance_designer",
    "zbrush": "zbrush",
    "marvelous": "marvelous",
    "mari": "mari",
    "photoshop": "photoshop",
    "unreal": "unreal",
    "blender": "blender",
}
RUN_SOFT_CHOICES: tuple[str, ...] = ("auto", *RUN_SOFTS)

Values = dict[str, Any]

# Starts launcher key on a scene; True once the software started.
LaunchFile = Callable[[str, str], bool]


def _launch_alone(launcher_key: str, scene: str) -> bool:
    """Without a host: the DCCs detected on this machine, no exe chosen by hand, no startup scripts."""
    launcher = Launcher(
        Detector(NoCustomPaths(), os.environ), start_detached, os.environ, NO_EMPTY_SCENE_START, no_default_scene
    )
    return launcher.launch_dcc(launcher_key, scene)


_launch: LaunchFile = _launch_alone


def use_launcher(launch: LaunchFile) -> None:
    """Plug the host's launch function."""
    global _launch
    _launch = launch


# -- Run --------------------------------------------------------------------------------------------


def _run_args(ctx: NodeContext, inputs: Values, params: Values) -> tuple[Path, str]:
    path = as_path(ctx, inputs.get("path"), "fichier à ouvrir")
    soft = str(params.get("soft") or "auto").strip().lower()

    if soft == "auto":
        key = RUN_EXTENSIONS.get(path.suffix.lower())
        if not key:
            raise NodeError(
                f"Pas de logiciel connu pour l'extension `{path.suffix or '(aucune)'}` : "
                "choisis `soft` (maya, houdini, nuke...)",
                code=ERROR_INVALID,
            )
        return path, key

    key = RUN_SOFTS.get(soft)
    if not key:
        known = ", ".join(sorted(set(RUN_SOFTS)))
        raise NodeError(f"Logiciel inconnu '{soft}' (auto, {known})", code=ERROR_INVALID)
    return path, key


def _simulate_run(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    path, soft = _run_args(ctx, inputs, params)
    line = {"kind": "run", "text_fr": f"ouvrirait {path} avec {soft} (rien n'est lance)", "path": str(path)}
    return {"lines": [line], "outputs": {"launched": True}}


@flow_node(
    "action.run",
    "Run",
    icon="Play",
    inputs=[
        port("exec", "exec", required=True),
        port(
            "path",
            "path",
            "Scène ou fichier à ouvrir",
            "Scene or file to open",
            "assets/CHR/HERO/HERO_mod.ma",
            required=True,
        ),
    ],
    outputs=[
        port("then", "exec", "Suite si réussi", "Next step on success"),
        port("on_error", "exec", "Suite en cas d'erreur", "Next step on error"),
        port("launched", "bool", "Le logiciel a démarré", "The software started", True),
    ],
    params=[
        port(
            "soft",
            "str",
            "Logiciel : auto (par extension), maya, houdini, nuke, painter...",
            "Software: auto (from the extension), maya, houdini, nuke, painter...",
            "auto",
            default="auto",
            choices=RUN_SOFT_CHOICES,
        )
    ],
    effect=True,
    simulate=_simulate_run,
    shelf=50,
    aliases=["ouvrir", "open", "lancer", "launch"],
    doc_fr="Ouvre un fichier dans son logiciel (Maya, Houdini, Nuke...), détaché de FLUX.",
    doc_en="Opens a file in its software (Maya, Houdini, Nuke...), detached from FLUX.",
)
def run(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Open the file in its software; the run does not wait for it."""
    path, soft = _run_args(ctx, inputs, params)
    if not path.exists():
        raise NodeError(f"Fichier introuvable : {path}")

    if not _launch(soft, str(path)):
        raise NodeError(f"{soft} n'a pas pu être lancé : logiciel introuvable sur ce poste (Réglages > Logiciels)")

    ctx.log(f"{path} ouvert avec {soft}")
    return {"launched": True}
