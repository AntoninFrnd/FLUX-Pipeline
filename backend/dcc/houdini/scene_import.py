"""Merge a Houdini scene (.hip) of the project into the scene open in Houdini.

FLUX never opens a scene: the open one keeps its name, its unsaved work and its variables, so no save can be
overwritten. Measured in hython 22.0.474 (2026-12-23), a plain merge has two traps handled here:

* it replaces the global variables ($JOB, $SEQ...) of the open scene by those of the merged file. The open scene gets
  its own back, so the merged nodes that read "$JOB/..." of another project get the full path instead;
* a non-commercial file turns the whole session, then every scene it saves, non-commercial, without a word.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path
from flux_runtime.logs import get_logger

from dcc.houdini.client import HoudiniClient, houdini_client
from dcc.houdini.project_root import PROJECT_ROOT_CODE

log = get_logger(__name__)

SCENE_EXTS = frozenset({".hip", ".hiplc", ".hipnc"})

# First bytes of a limited scene. The extension is not enough: a non-commercial session can save under ".hip".
_LICENSE_MARKS = {b"HouNC": "Apprentice", b"HouLC": "Indie"}
_LICENSE_EXTS = {".hipnc": "Apprentice", ".hiplc": "Indie"}

# Runs inside Houdini, after the lines that set SCENE, SCENE_LICENSE and ACCEPT_LICENSE.
_MERGE_CODE = '''
import re

import hou


def global_variables():
    """Global variables of the scene. HIP, HIPFILE and HIPNAME follow the file name: Houdini owns them."""
    listing = hou.hscript("set -g")[0]
    variables = dict(re.findall(r"^(\\w+)\\t= (.*)$", listing, re.MULTILINE))
    for name in ("HIP", "HIPFILE", "HIPNAME"):
        variables.pop(name, None)
    return variables


def flux_work_nodes():
    nodes = []
    for category in (hou.sopNodeTypeCategory(), hou.lopNodeTypeCategory()):
        node_type = category.nodeTypes().get("flux_work")
        if node_type is not None:
            nodes.extend(node_type.instances())
    return nodes


def session_license():
    return str(hou.licenseCategory()).split(".")[-1]


def top_nodes():
    return {node.path() for root in hou.node("/").children() for node in root.children()}


def keep_files(paths, job):
    """The nodes at *paths* came with *job* as their $JOB: name their files in full when the open scene has another."""
    if not job or _flux_folder_key(job) == _flux_folder_key(hou.getenv("JOB") or ""):
        return
    for path in paths:
        node = hou.node(path)
        for merged in (node, *node.allSubChildren(recurse_in_locked_nodes=False)):
            for parm in merged.parms():
                is_text = parm.parmTemplate().dataType() == hou.parmData.String
                if not is_text or parm.keyframes() or parm.isLocked():
                    continue
                text = parm.unexpandedString()
                if "$JOB" in text or "${JOB}" in text:
                    parm.set(text.replace("${JOB}", job).replace("$JOB", job))


def merge():
    variables = global_variables()
    work_nodes = flux_work_nodes()
    nodes = top_nodes()
    license_before = session_license()

    # The nodes are merged even when Houdini reports a load warning (a missing HDA for example).
    warning = ""
    try:
        hou.hipFile.merge(SCENE)
    except hou.LoadWarning as exc:
        warning = exc.instanceMessage()

    merged_variables = global_variables()
    for name, value in variables.items():
        if merged_variables.get(name) != value:
            hou.hscript("set -g %s = '%s'" % (name, value.replace("'", "\\\\'")))

    flux_set_job(SCENE)
    new_nodes = sorted(top_nodes() - nodes)
    merged_job = merged_variables.get("JOB", "")
    keep_files(new_nodes, merged_job if os.path.isdir(merged_job) else flux_project_root(SCENE))

    # One FLUX Work per scene: the one of the open scene knows which task the scene belongs to.
    if work_nodes:
        for node in flux_work_nodes():
            if node not in work_nodes:
                node.destroy()

    license_after = session_license()
    return {"merged": True, "nodes": sorted(top_nodes() - nodes), "warning": warning,
            "license": license_after, "license_changed": license_after != license_before}


# From the most to the least restricted: merging a more restricted scene restricts the session.
RESTRICTED = ("Apprentice", "Indie")
session = session_license()
restricts = SCENE_LICENSE in RESTRICTED and (
    session == "Commercial" or (session == "Indie" and SCENE_LICENSE == "Apprentice"))
if restricts and not ACCEPT_LICENSE:
    result = {"merged": False, "needs_license_confirmation": True, "license": SCENE_LICENSE}
else:
    result = merge()
'''


def scene_license(scene: Path) -> str:
    """License a limited scene imposes ("Apprentice", "Indie"), empty for a commercial scene."""
    with scene.open("rb") as stream:
        mark = stream.read(5)
    return _LICENSE_MARKS.get(mark) or _LICENSE_EXTS.get(scene.suffix.lower(), "")


def import_scene(scene: Path, *, accept_license: bool = False, client: HoudiniClient | None = None) -> dict[str, Any]:
    """Merge *scene* into the open Houdini scene.

    ``result`` holds ``merged``, the new top ``nodes``, a load ``warning`` and ``license_changed``. A scene that would
    restrict the license of the session is not merged without *accept_license*: ``needs_license_confirmation`` instead.
    """
    path = str(scene).replace("\\", "/")
    parameters = f"SCENE = {path!r}\nSCENE_LICENSE = {scene_license(scene)!r}\nACCEPT_LICENSE = {accept_license!r}\n"

    response = (client or houdini_client).run(parameters + PROJECT_ROOT_CODE + _MERGE_CODE)
    if response.get("ok"):
        log.info("Scene import %s -> %s", scene.name, response.get("result"))
    else:
        log.error("Scene import %s failed: %s", scene.name, response.get("error"))
    return response
