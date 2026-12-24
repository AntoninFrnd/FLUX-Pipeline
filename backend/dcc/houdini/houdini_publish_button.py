"""What "Publier" of the FLUX Export node does for the model, look or rig of an asset: publish as USD through FLUX.

FLUX exports from this Houdini, checks, stores and assembles; the node only gathers the entity and shows the answer.
"""

# hou ships no type stubs.
# pyright: reportMissingImports=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportUnknownParameterType=false

from __future__ import annotations

import sys
import threading
from typing import Any

import hou

from dcc import flux_client

_TITLE = "FLUX · Publier en USD"
_ENTITY = ("type", "name", "step", "task", "variant")

# hou ships no type stubs.
_Node = Any


def fill_from_scene(node: _Node) -> None:
    """Fill the entity of a new node from the name of the open scene; what the artist can read and change."""
    if node.evalParm("project"):
        return
    try:
        scene = flux_client.guess_scene(hou.hipFile.path())
    except flux_client.FluxError as exc:
        _status(node, str(exc))
        return
    if not scene["name"]:
        return
    node.parm("project").set(scene["project"])
    for key in _ENTITY:
        node.parm(f"flux_{key}").set(scene[key])


def department_of(node: _Node) -> str:
    """The USD department the node publishes, "" when it publishes a plain file."""
    if node.evalParm("flux_kind") or not node.evalParm("flux_format").startswith("usd"):
        return ""
    try:
        steps = flux_client.guess_scene("")["steps"]
    except flux_client.FluxError:
        return ""
    step = node.evalParm("flux_step")
    return next((department for department, of_step in steps.items() if of_step == step), "")


def publish(node: _Node, department: str, reason: str = "") -> None:
    """Ask FLUX to publish what *node* holds as *department*.

    FLUX exports from this Houdini while it answers: the request leaves from a thread, so the main thread stays free.
    """
    source = _source_path(node)
    if not source:
        _status(node, "Branche une géométrie, ou choisis l'objet à exporter.")
        return
    entity = {key: node.evalParm(f"flux_{key}") for key in _ENTITY}
    entity["project"] = node.evalParm("project")
    try:
        filename = flux_client.publish_name(entity)
    except flux_client.FluxError as exc:
        _status(node, str(exc))
        return
    body = {
        "project_name": entity["project"],
        "filename": filename,
        "department": department,
        "nodes": [source],
        "description": node.evalParm("description"),
        "override_reason": reason,
    }
    # Several Houdini can run: FLUX must export from this one.
    server = sys.modules.get("flux_houdini_server")
    if server is not None:
        body["port"] = server._httpd.server_address[1]
    _status(node, "Publication en cours...")
    path = node.path()

    def ask() -> None:
        answer = flux_client.publish_usd("houdini", body)
        # A Houdini with no window never runs deferred calls.
        if not hou.isUIAvailable():
            _show(path, department, answer)
            return
        import hdefereval  # noqa: PLC0415 - only exists with the interface

        hdefereval.executeDeferred(_show, path, department, answer)

    threading.Thread(target=ask, daemon=True).start()


def _source_path(node: _Node) -> str:
    """The node FLUX reads: what is wired in (a character keeps its three outputs), or the picked object's geometry."""
    if node.type().category().name() == "Object":
        picked = node.parm("source_obj").evalAsNode()
        source = picked.renderNode() if picked is not None else None
    else:
        source = node.inputs()[0] if node.inputs() else None
    return source.path() if source is not None else ""


def _show(path: str, department: str, answer: flux_client.Answer) -> None:
    node = hou.node(path)
    if node is None:
        return
    text = "\n".join(answer.lines)
    _status(node, " | ".join(answer.lines))
    if not hou.isUIAvailable():
        return

    if not answer.needs_reason:
        severity = hou.severityType.Message if answer.published else hou.severityType.Warning
        hou.ui.displayMessage(text, title=_TITLE, severity=severity)
        return
    choice, reason = hou.ui.readInput(
        f"{text}\n\nPour publier quand même, écris pourquoi :",
        buttons=("Publier", "Annuler"),
        close_choice=1,
        title=_TITLE,
    )
    if choice == 0 and reason.strip():
        publish(node, department, reason.strip())


def _status(node: _Node, message: str) -> None:
    node.parm("status_msg").set(message)
