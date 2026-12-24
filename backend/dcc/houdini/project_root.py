"""$JOB, the project folder of a Houdini scene: the code that sets it and writes the paths from it.

Houdini saves $JOB in the scene, so a path stored as "$JOB/..." opens on a machine without FLUX. The code runs inside
Houdini: the HDAs embed it, the import scripts carry it, and the autostart installs it in the user's scripts folder.

Measured in hython 22.0.474 (2026-12-24): Houdini always gives $JOB a value, the folder it was started from; it saves
that value too, keeps it after File > New, and the value of a scene wins over the environment. AfterClear is sent by
File > New (isNewFile is True) and in the middle of a load (False, before the scene brings its own $JOB).
"""

from __future__ import annotations

PROJECT_ROOT_CODE = '''
import os
import sys

# Folder FLUX keeps at the root of every project: it marks the root, wherever the project was moved.
FLUX_SETUP_FOLDER = "_flux_setup"


def _flux_folder_key(path):
    return os.path.normcase(os.path.normpath(path))


def _flux_full_path(path):
    import hou
    return os.path.abspath(hou.text.expandString(path)).replace(os.sep, "/")


def flux_project_root(path):
    """The project folder that holds *path*, "" outside a project."""
    folder = _flux_full_path(path)
    while folder != os.path.dirname(folder):
        folder = os.path.dirname(folder)
        if os.path.isdir(os.path.join(folder, FLUX_SETUP_FOLDER)):
            return folder
    return ""


def flux_has_job():
    """True when the scene has a $JOB of its own: a folder that exists and is not a default of Houdini."""
    import hou
    job = hou.getenv("JOB") or ""
    if not os.path.isdir(job):
        return False
    defaults = [_flux_folder_key(os.getcwd()), _flux_folder_key(os.path.expanduser("~"))]
    houdini = _flux_folder_key(os.path.realpath(hou.getenv("HFS") or job + "/none"))
    in_houdini = (_flux_folder_key(os.path.realpath(job)) + os.sep).startswith(houdini + os.sep)
    return _flux_folder_key(job) not in defaults and not in_houdini


def _flux_on_scene_event(event):
    import hou
    if event == hou.hipFileEventType.AfterClear and hou.hipFile.isNewFile() and flux_has_job():
        # File > New keeps the $JOB of the previous scene: back to the default of Houdini.
        hou.putenv("JOB", os.environ.get("JOB") or os.getcwd())
        hou.hscript("varchange JOB")
    elif event in (hou.hipFileEventType.AfterLoad, hou.hipFileEventType.BeforeSave):
        flux_set_job(hou.hipFile.path())


def _flux_watch_scenes():
    """Follow the scenes of this session, once for all the HDAs and scripts that carry this code."""
    import hou
    if not sys.__dict__.get("_flux_job_watched"):
        sys._flux_job_watched = True
        hou.hipFile.addEventCallback(_flux_on_scene_event)


def flux_set_job(path):
    """$JOB of the open scene = the project that holds *path*. A $JOB the scene already has stays."""
    import hou
    _flux_watch_scenes()
    root = flux_project_root(path)
    if not root or flux_has_job() or _flux_folder_key(hou.getenv("JOB") or "") == _flux_folder_key(root):
        return
    hou.putenv("JOB", root)
    hou.hscript("varchange JOB")


def flux_scene_path(path):
    """*path* as the scene stores it: "$JOB/..." inside the folder of $JOB, unchanged elsewhere."""
    import hou
    flux_set_job(path)
    full = _flux_full_path(path)
    job = _flux_full_path(hou.getenv("JOB") or "/")
    inside = _flux_folder_key(full).startswith(_flux_folder_key(job) + os.sep)
    # Houdini started from the project folder: its default is the right $JOB.
    if inside and (flux_has_job() or _flux_folder_key(flux_project_root(path)) == _flux_folder_key(job)):
        return "$JOB" + full[len(job):]
    return path.replace(os.sep, "/")


def flux_store_file(node, file):
    """Every parameter that reads *file*, on *node* or inside it (an Alembic archive), names it from $JOB."""
    import hou
    stored = flux_scene_path(file)
    if not stored.startswith("$JOB"):
        return
    wanted = _flux_folder_key(_flux_full_path(file))
    for holder in (node, *node.allSubChildren(recurse_in_locked_nodes=False)):
        for parm in holder.parms():
            if parm.parmTemplate().dataType() != hou.parmData.String or parm.keyframes() or parm.isLocked():
                continue
            value = parm.eval()
            if value and _flux_folder_key(value) == wanted:
                parm.set(stored)
'''

# Added by the autostart: the scenes of the session are watched from the start, not from the first FLUX node.
WATCH_CODE = """

import hou
flux_set_job(hou.hipFile.path())
"""
