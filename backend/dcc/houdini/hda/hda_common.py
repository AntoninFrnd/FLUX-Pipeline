"""
FLUX - pieces shared by the Houdini HDA builders (V9-08, L8).

ICON_PATH   the FLUX logo embedded as the IconSVG section (Houdini 22 draws SVG, not PNG).
FINALIZE    end of a LOP builder script run inside Houdini: once ``_asset`` (the new HDA
            node), ``_PM_CODE`` (its PythonModule), ``_ptg`` (parm interface),
            ``_ICON_PATH`` and ``_HDA_PATH`` exist, it writes the Python sections, the
            interface and the icon, saves and installs the .hda and deletes the build node.
MODULE_BASE head of every PythonModule: the calls to FLUX and $JOB (project_root.py). An HDA holds
            all its code: it cooks and keeps its files without FLUX. Only the menus that list
            publishes and the buttons need FLUX, and they say so when it is closed.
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

ICON_PATH = str(Path(__file__).parents[3] / "resources" / "shelves" / "houdini" / "flux_hda.svg")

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
