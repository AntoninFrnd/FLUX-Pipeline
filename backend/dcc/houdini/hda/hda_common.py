"""
FLUX - pieces shared by the Houdini HDA builders (V9-08, L8).

icon_file   the drawing of a node, embedded as its IconSVG section (Houdini 22 draws SVG, not PNG).
FINALIZE    end of a LOP builder script run inside Houdini: once ``_asset`` (the new HDA
            node), ``_PM_CODE`` (its PythonModule), ``_ptg`` (parm interface),
            ``_ICON_PATH`` and ``_HDA_PATH`` exist, it writes the Python sections, the
            interface and the icon, saves and installs the .hda and deletes the build node.
MODULE_BASE head of the PythonModule of the nodes that ask FLUX (publish, work, farm): the calls to
            FLUX and $JOB (project_root.py). They say so when FLUX is closed.
READER_CODE what a node that imports adds after them: it reads the folders of the project
            (project_reader.py), FLUX is not needed.

An HDA holds all its code: a fix needs the HDA installed again.
"""

from __future__ import annotations

from pathlib import Path

from dcc.houdini.project_root import PROJECT_ROOT_CODE

_FLUX_CLIENT = '''
import json, os, sys, time, urllib.error, urllib.parse, urllib.request

# A closed FLUX takes 2 s to refuse a call: a scene full of FLUX nodes asks once, then waits this long.
# Kept on sys: every HDA has its own module, they share the answer.
_OFFLINE_S = 10.0
_flux_state = sys.__dict__.setdefault("_flux_state", {"offline_until": 0.0})

def _flux_port():
    try:
        return int(os.environ.get("FLUX_PORT") or
                   open(os.path.join(os.environ.get("APPDATA",""), "FLUX", "backend_port")).read())
    except Exception:
        return 8765

def _is_offline():
    return time.monotonic() < _flux_state["offline_until"]

def _ask_again():
    """A button was pressed: ask FLUX even when it was closed a moment ago."""
    _flux_state["offline_until"] = 0.0

def _call(request, timeout):
    """The answer of FLUX. "_offline" in it: no usable answer, never cached, never read as "nothing there"."""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:
        try:
            error = json.loads(exc.read()).get("detail", str(exc))
        except Exception:
            error = str(exc)
        return {"ok": False, "error": error, "_offline": True}
    except urllib.error.URLError as exc:            # not even connected
        _flux_state["offline_until"] = time.monotonic() + _OFFLINE_S
        return {"ok": False, "error": "FLUX injoignable (%s)" % exc, "_offline": True}
    except Exception as exc:                        # connected, but no answer in time or not JSON
        return {"ok": False, "error": "FLUX injoignable (%s)" % exc, "_offline": True}

def _get(path, /, _timeout=10, **params):
    if _is_offline():
        return {"ok": False, "error": "FLUX injoignable", "_offline": True}
    # Encode: library keys carry ":" and free paths spaces / accents.
    query = urllib.parse.urlencode({k: v for k, v in params.items() if v})
    return _call("http://127.0.0.1:%d%s%s" % (_flux_port(), path, "?" + query if query else ""), _timeout)

def _post(path, payload, _timeout=60):
    return _call(urllib.request.Request("http://127.0.0.1:%d%s" % (_flux_port(), path),
                                        data=json.dumps(payload).encode(),
                                        headers={"Content-Type": "application/json"}, method="POST"), _timeout)

_TTL = 30.0
_cache = {}

def _cached(key, fetch):
    """fetch() -> (data, ok). Only good answers are cached: an error is retried."""
    now = time.monotonic()
    if key in _cache and now < _cache[key][0]:
        return _cache[key][1]
    data, ok = fetch()
    if ok:
        _cache[key] = (now + _TTL, data)
    return data

def _flat(values):
    """Houdini menu list: value, label, value, label..."""
    out = []
    for v in values:
        out += [v, v]
    return out

def _menu(values, empty):
    """Menu of *values*, or one line that says why there is none."""
    return _flat(values) or ["", "FLUX offline" if _is_offline() else empty]
'''

MODULE_BASE = _FLUX_CLIENT + PROJECT_ROOT_CODE

_IMPORT_NODE = '''
import time

# A menu is asked again at every redraw of the parameters: the assembled files are listed once in a while.
_LIST_SECONDS = 10.0
_assembled_lists = {}


def _pval(node, name):
    """Value of a parameter, "" when the node does not have it."""
    p = node.parm(name)
    return p.evalAsString() if p is not None else ""


def _set(node, name, value):
    p = node.parm(name)
    if p is not None:
        p.set(value)


def _status(node, message):
    _set(node, "status_msg", message)


def _items(values, empty):
    """Houdini menu list (value, label, value, label...), or one line that says why it is empty."""
    out = []
    for value in values:
        out += [value, value]
    return out or ["", empty]


def _scene_project():
    import hou
    return hou.getenv("JOB") if flux_has_job() else ""


def _projects_folder():
    import hou
    return projects_folder(hou.getenv("FLUX") or "", _scene_project())


def project_dir(node):
    """The folder of the project of the node, None when this machine does not have it."""
    name = _pval(node, "project")
    if not name:
        return None
    scene_project = Path(_scene_project() or "/")
    if scene_project.name.lower() == name.lower():
        return scene_project
    folder = _projects_folder()
    return folder / name if folder is not None and (folder / name).is_dir() else None


def menu_project(node):
    folder = _projects_folder()
    return _items(subfolders(folder) if folder is not None else [], "aucun projet")


def _assembled(node, fresh=False):
    """The assembled files of the project of the node."""
    project = project_dir(node)
    if project is None:
        return []
    read_at, files = _assembled_lists.get(project, (0.0, []))
    if fresh or not files or time.monotonic() - read_at > _LIST_SECONDS:
        files = assembled_files(project)
        _assembled_lists[project] = (time.monotonic(), files)
    return files


def _reload(node, inner_nodes):
    """Houdini keeps a file it has read: read it again, it may have been published since."""
    for name in inner_nodes:
        inner = node.node(name)
        button = inner.parm("reload") if inner is not None else None
        if button is not None:
            button.pressButton()


def on_created(node):
    if not _pval(node, "project"):
        _set(node, "project", Path(_scene_project() or "").name)
'''

READER_CODE = Path(__file__).with_name("project_reader.py").read_text("utf-8") + _IMPORT_NODE

_ICONS = Path(__file__).parents[3] / "resources" / "shelves" / "icons"


def icon_file(tool: str) -> str:
    """The icon of a FLUX node or shelf tool ("import", "shot"...), the same drawing in every software."""
    return str(_ICONS / f"flux_{tool}.svg")


FINALIZE = """
_def = _asset.type().definition()
for _sec, _code in (("PythonModule", _PM_CODE),
                    # kwargs['type'], not hou.phm(): while a scene loads, hou.pwd() is not
                    # the node, so hou.phm() is another module ("no attribute on_loaded").
                    ("OnCreated", "kwargs['type'].hdaModule().on_created(kwargs['node'])"),
                    ("OnLoaded", "kwargs['type'].hdaModule().on_loaded(kwargs['node'])")):
    if _sec in _def.sections():
        _def.sections()[_sec].setContents(_code)
    else:
        _def.addSection(_sec, _code)
# Without "<section>/IsPython" Houdini runs OnCreated / OnLoaded as HScript ("Unknown
# command: hou.phm"): the node never resolved itself at creation or scene open.
for _sec in ("PythonModule", "OnCreated", "OnLoaded"):
    _def.setExtraFileOption(_sec + "/IsPython", True)
    _def.setExtraFileOption(_sec + "/IsScript", True)
_def.setParmTemplateGroup(_ptg)
try:
    import os as _os
    if _os.path.isfile(_ICON_PATH):
        with open(_ICON_PATH, "rb") as _f:
            _bytes = _f.read()
        if "IconSVG" in _def.sections():
            _def.sections()["IconSVG"].setContents(_bytes)
        else:
            _def.addSection("IconSVG", _bytes)
        _def.setIcon("opdef:.?IconSVG")
except Exception:
    pass
_def.save(_HDA_PATH)
# As a file of the otls folder: by default the library belongs to the open scene, and
# File > New takes the node away until Houdini restarts.
hou.hda.installFile(_HDA_PATH, "Scanned Asset Library Directories", change_oplibraries_file=False)
_asset.destroy()
"""
