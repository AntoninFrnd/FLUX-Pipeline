"""The "Publier" button of the FLUX shelf: publish the model, look or rig of an asset as USD through FLUX.

The window only gathers the entity and shows the answer: FLUX exports from this Maya, checks, stores and assembles.
"""

# maya.cmds ships no type stubs.
# pyright: reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any, cast

from core.constants import DCC_PORT_RANGES

from dcc import flux_client

try:
    import maya.cmds as cmds
    import maya.utils as maya_utils
except ImportError:
    cmds = cast("Any", None)
    maya_utils = cast("Any", None)

_WINDOW = "fluxPublishUsd"
_TITLE = "FLUX · Publier en USD"
_FIELDS = (("project", "Projet"), ("type", "Type"), ("name", "Nom"), ("task", "Tâche"), ("variant", "Variante"))
_NO_PORT = "Le bridge FLUX de cette session n'est pas ouvert : clique sur Connect puis réessaie."

Show = Callable[[flux_client.Answer], None]


def open_window() -> None:
    """Show the publish window, filled from the name of the open scene."""
    try:
        scene = flux_client.guess_scene(cmds.file(query=True, sceneName=True))
    except flux_client.FluxError as exc:
        _show_lines([str(exc)])
        return

    if cmds.window(_WINDOW, exists=True):
        cmds.deleteUI(_WINDOW)
    cmds.window(_WINDOW, title=_TITLE, sizeable=False)
    cmds.columnLayout(adjustableColumn=True, rowSpacing=4, columnOffset=("both", 8))
    fields: dict[str, str] = {}
    for key, label in _FIELDS:
        fields[key] = cmds.textFieldGrp(label=label, text=scene.get(key, ""))

    steps: dict[str, str] = scene["steps"]
    menu = cmds.optionMenuGrp(label="Département")
    for department in steps:
        cmds.menuItem(label=department)
    for department, step in steps.items():
        if step == scene["step"]:
            cmds.optionMenuGrp(menu, edit=True, value=department)

    cmds.text(label="Publie la sélection.", align="left")

    def on_publish(*_: object) -> None:
        entity: dict[str, str] = {}
        for key, field in fields.items():
            entity[key] = cmds.textFieldGrp(field, query=True, text=True).strip()
        department = cmds.optionMenuGrp(menu, query=True, value=True)
        entity["step"] = steps[department]
        cmds.deleteUI(_WINDOW)
        publish(entity, department, _show_answer(entity, department))

    cmds.button(label="Publier", command=on_publish)
    cmds.showWindow(_WINDOW)


def publish(entity: dict[str, str], department: str, show: Show, reason: str = "") -> None:
    """Ask FLUX to publish the selection as *department* of *entity*, then call *show* with what happened.

    FLUX exports from this Maya while it answers: the request leaves from a thread, so the main thread stays free.
    """
    port = _own_port()
    if port is None:
        show(flux_client.Answer(False, [_NO_PORT]))
        return
    try:
        filename = flux_client.publish_name(entity)
    except flux_client.FluxError as exc:
        show(flux_client.Answer(False, [str(exc)]))
        return
    body = {
        "project_name": entity["project"],
        "filename": filename,
        "department": department,
        "override_reason": reason,
        "port": port,
    }

    def ask() -> None:
        answer = flux_client.publish_usd("maya", body)
        # A Maya with no window never runs deferred calls.
        if cmds.about(batch=True):
            show(answer)
        else:
            maya_utils.executeDeferred(show, answer)

    threading.Thread(target=ask, daemon=True).start()


def _own_port() -> int | None:
    """The commandPort of this Maya: several can be open, FLUX must export from this one."""
    first, count = DCC_PORT_RANGES["Maya"]
    for port in range(first, first + count):
        # The name FLUX and its Connect button open the port with. Maya may raise instead of answering False.
        try:
            is_open = cmds.commandPort(f"127.0.0.1:{port}", query=True)
        except RuntimeError:
            continue
        if is_open:
            return port
    return None


def _show_answer(entity: dict[str, str], department: str) -> Show:
    def show(answer: flux_client.Answer) -> None:
        if not answer.needs_reason:
            _show_lines(answer.lines)
            return
        choice = cmds.promptDialog(
            title=_TITLE,
            message=_lines_text([*answer.lines, "", "Pour publier quand même, écris pourquoi :"]),
            button=["Publier", "Annuler"],
            defaultButton="Publier",
            cancelButton="Annuler",
            dismissString="Annuler",
        )
        reason = cmds.promptDialog(query=True, text=True).strip()
        if choice == "Publier" and reason:
            publish(entity, department, show, reason)

    return show


def _show_lines(lines: list[str]) -> None:
    cmds.confirmDialog(title=_TITLE, message=_lines_text(lines), button=["OK"])


def _lines_text(lines: list[str]) -> str:
    return "\n".join(lines)
