# dcc_context.py — what a running Maya / Houdini instance has open (best effort).
#
# Extracted from routers/dcc.py (P5): the Publisher instance picker (/dcc/instances)
# and the Flows scheduler (event.scene_opened, by polling) both read it. P6b: Nuke too
# (its bridge runs code: the open script and the selected nodes). Never raises:
# an instance that does not answer reads as an empty scene.

from __future__ import annotations

from typing import Any, cast

SELECTION_LIMIT = 50
_MAYA_CONTEXT_EXPR = (
    "'\\n'.join([__import__('maya.cmds', fromlist=['cmds']).file(q=True, sceneName=True) or '']"
    " + (__import__('maya.cmds', fromlist=['cmds']).ls(sl=True) or [])[:50])"
)
_NUKE_CONTEXT_CODE = "result = [nuke.root().name()] + [n.fullName() for n in nuke.selectedNodes()]"


def instance_context(dcc: str, port: int) -> dict[str, Any]:
    """{"scene", "selection"} of one running instance, empty when unknown.

    With two Maya or Houdini open, the Publisher shows what each one would publish: Maya selected
    objects, Houdini and Nuke selected nodes.
    """
    try:
        if dcc == "Maya":
            return _maya_context(port)
        if dcc == "Houdini":
            return _houdini_context(port)
        if dcc == "Nuke":
            context = _nuke_context(port)
            if context:
                return context
    except Exception:  # noqa: BLE001 - a label is best effort
        pass
    return {"scene": "", "selection": []}


def _maya_context(port: int) -> dict[str, Any]:
    from dcc.maya.maya_connection import send_command_direct  # noqa: PLC0415 - only for this software

    answer = send_command_direct(_MAYA_CONTEXT_EXPR, timeout=2.0, port=port)
    lines: list[str] = []
    for line in (answer or "").strip("\x00").splitlines():
        lines.append(line.strip())
    scene = lines[0] if lines else ""
    selection: list[str] = []
    for name in lines[1:]:
        if name:
            selection.append(name)
    return {"scene": scene, "selection": selection}


def _houdini_context(port: int) -> dict[str, Any]:
    from dcc.houdini.client import HoudiniClient  # noqa: PLC0415 - only for this software

    # the DCC clients are not typed yet, hence the casts
    client = HoudiniClient(port=port)
    state = cast("dict[str, Any]", client._get("/state"))  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]
    selection: list[str] = []
    for node in cast("list[object]", state.get("selected_nodes") or []):
        selection.append(str(node))
    return {"scene": str(state.get("hip_file") or ""), "selection": selection[:SELECTION_LIMIT]}


def _nuke_context(port: int) -> dict[str, Any] | None:
    """None when Nuke did not answer with the script name and its selection."""
    from dcc.nuke.client import NukeClient  # noqa: PLC0415 - only for this software

    client = NukeClient(port=port)
    answer = cast("dict[str, Any]", client.run(_NUKE_CONTEXT_CODE, timeout=2.0))  # pyright: ignore[reportUnknownMemberType]
    names = answer.get("result") if answer.get("ok") else None
    if not isinstance(names, list) or not names:
        return None
    names = cast("list[object]", names)
    scene = str(names[0] or "")
    selection: list[str] = []
    for name in names[1:]:
        selection.append(str(name))
    # an unsaved Nuke script is called "Root"
    return {"scene": "" if scene == "Root" else scene, "selection": selection[:SELECTION_LIMIT]}
