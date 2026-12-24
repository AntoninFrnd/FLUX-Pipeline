"""The running Maya and Houdini, as flux_work asks for them to save, open or start a scene (ADR 0103)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path
from flux_work import SceneSetup, SceneState, SessionError, WorkRef

from dcc.houdini.client import HoudiniClient, houdini_client
from dcc.houdini.lookdev_scene import lookdev_code
from dcc.maya.import_prep import call_maya_update

# A heavy scene takes minutes to write: giving up earlier would report a failure while it is still being saved.
SAVE_TIMEOUT_S = 600.0

_HOUDINI_STATE = """
path = "" if hou.hipFile.isNewFile() else hou.hipFile.path()
# A new scene counts as modified as soon as its frame range is set: only its nodes tell there is work to lose.
nodes = [node for network in ("/obj", "/stage", "/out", "/mat") for node in hou.node(network).children()]
modified = hou.hipFile.hasUnsavedChanges() and bool(path or nodes)
result = {"path": path, "software_version": hou.applicationVersionString(),
          "license": str(hou.licenseCategory()).split(".")[-1], "modified": modified}
"""

# After the line that sets PATH. A node type missing on this machine is a warning, not a refusal; the FLUX Work of the
# scene reads its task from the file by itself.
_HOUDINI_OPEN = """
hou.hipFile.load(PATH, suppress_save_prompt=True, ignore_load_warnings=True)
result = True
"""

# After the lines that set TEMPLATE, FPS and FRAMES.
_HOUDINI_NEW = """
if TEMPLATE:
    hou.hipFile.load(TEMPLATE, suppress_save_prompt=True, ignore_load_warnings=True)
else:
    hou.hipFile.clear(suppress_save_prompt=True)
hou.setFps(FPS)
if FRAMES:
    hou.playbar.setFrameRange(*FRAMES)
    hou.playbar.setPlaybackRange(*FRAMES)
    hou.setFrame(FRAMES[0])
result = True
"""

# After the lines that set PATH, VERSION and REF. The FLUX Work of the scene must know its new version before the
# file is written: a parameter set after the save would mark the fresh version as modified.
_HOUDINI_SAVE = """
def work_nodes():
    nodes = []
    for category in (hou.sopNodeTypeCategory(), hou.lopNodeTypeCategory()):
        node_type = category.nodeTypes().get("flux_work")
        if node_type is not None:
            nodes.extend(node_type.instances())
    return nodes


# The node handles sequences and shots only: the scene of an asset leaves it on no task.
context = {key: REF[key] if REF["seq"] else "" for key in ("project", "seq", "shot", "task")}
values = {"loaded_" + key: value for key, value in context.items()}
values["loaded_version"] = VERSION if REF["seq"] else ""
values["read_only"] = 0
if REF["seq"]:
    values.update(context)

former = []
for node in work_nodes():
    for name, value in values.items():
        parm = node.parm(name)
        if parm is not None:
            former.append((parm, parm.eval()))
            parm.set(value)
try:
    hou.hipFile.save(PATH)
except hou.Error:
    for parm, value in former:
        parm.set(value)
    raise
result = True
"""


@dataclass(frozen=True)
class MayaSession:
    """The Maya listening on *port*."""

    port: int

    def state(self) -> SceneState:
        """The open scene."""
        answer = self._call("scene_state")
        return SceneState(
            path=answer["path"],
            ext=answer["ext"],
            software_version=answer["software_version"],
            modified=answer["modified"],
        )

    def save_as(self, path: str, ref: WorkRef, version: str) -> None:
        """Write the open scene to *path*."""
        self._call("save_scene_as", path)

    def open(self, path: str) -> None:
        """Replace the open scene by *path*."""
        self._call("open_scene", path)

    def new(self, setup: SceneSetup) -> None:
        """Replace the open scene by an empty one; FLUX has no template for Maya."""
        first, last = setup.frames or ("", "")
        self._call("new_scene", str(setup.fps), str(first), str(last))

    def _call(self, function: str, *args: str) -> dict[str, Any]:
        answer = call_maya_update(self.port, function, *args, timeout=SAVE_TIMEOUT_S, module="work_save")
        if answer is None:
            raise SessionError("Maya ne repond pas : ouvre-le et connecte-le a FLUX")
        if not answer.get("ok"):
            raise SessionError(str(answer.get("error") or "Maya a refuse"))
        return answer


@dataclass(frozen=True)
class HoudiniSession:
    """The Houdini connected to FLUX."""

    client: HoudiniClient = houdini_client

    def state(self) -> SceneState:
        """The open scene. Its extension is left to the license, which decides it."""
        found = self._run(_HOUDINI_STATE)
        return SceneState(ext="", **found)

    def save_as(self, path: str, ref: WorkRef, version: str) -> None:
        """Write the open scene to *path*."""
        self._run(f"PATH = {path!r}\nVERSION = {version!r}\nREF = {asdict(ref)!r}\n" + _HOUDINI_SAVE)

    def open(self, path: str) -> None:
        """Replace the open scene by *path*."""
        self._run(f"PATH = {path!r}\n" + _HOUDINI_OPEN)

    def new(self, setup: SceneSetup) -> None:
        """Replace the open scene by the template of the step, or an empty one, with the subject to look at if any."""
        self._run(f"TEMPLATE = {setup.template!r}\nFPS = {setup.fps!r}\nFRAMES = {setup.frames!r}\n" + _HOUDINI_NEW)
        if setup.subject:
            self._run(lookdev_code(setup.subject))

    def _run(self, code: str) -> Any:  # noqa: ANN401 - what the code put in `result`
        answer = self.client.run(code, timeout=SAVE_TIMEOUT_S)
        if not answer.get("ok"):
            raise SessionError(str(answer.get("error") or "Houdini ne repond pas"))
        return answer.get("result")
