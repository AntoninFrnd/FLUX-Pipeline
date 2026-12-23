"""
FLUX - pieces shared by the Houdini HDA builders (V9-08, L8).

ICON_PATH   the FLUX logo embedded as the IconSVG section (Houdini 22 draws SVG, not PNG).
FINALIZE    end of a LOP builder script run inside Houdini: once ``_asset`` (the new HDA
            node), ``_PM_CODE`` (its PythonModule bootstrap), ``_ptg`` (parm interface),
            ``_ICON_PATH`` and ``_HDA_PATH`` exist, it writes the Python sections, the
            interface and the icon, saves and installs the .hda and deletes the build node.
"""

from __future__ import annotations

from pathlib import Path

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

# After FINALIZE: names the inputs (_INPUT_LABELS) in the network editor, from the
# definition installed at _HDA_PATH (category _CATEGORY). Cosmetic: never fails a build.
INPUT_LABELS = r"""
try:
    import re as _re
    _d = hou.hdaDefinition(_CATEGORY, _NAME, _HDA_PATH)
    _ds = _d.sections()["DialogScript"]
    _txt = _re.sub(r'\n[ \t]*inputlabel[ \t]+\d+[ \t]+"[^"\n]*"', "", _ds.contents())
    _ins = "".join('\n    inputlabel\t%d\t"%s"' % (_i + 1, _l) for _i, _l in enumerate(_INPUT_LABELS))
    _txt = _re.sub(r'(\n[ \t]*label[ \t]+[^\n]*)', lambda _m: _m.group(1) + _ins, _txt, count=1)
    _ds.setContents(_txt)
    _d.save(_HDA_PATH)
    hou.hda.installFile(_HDA_PATH, "Scanned Asset Library Directories", change_oplibraries_file=False)
except Exception:
    pass
"""
