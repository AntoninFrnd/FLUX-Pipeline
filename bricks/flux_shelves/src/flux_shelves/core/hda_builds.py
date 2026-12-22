"""The FLUX HDAs, how a live build is reported, and the scripts the brick runs inside Houdini.

No .hda is shipped: every HDA is built live from source in a connected Houdini, then copied to a staging folder that
an install with Houdini closed copies from.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple, cast

HOUDINI_SHELF_FILE = "Flux.shelf"
# Bytes every FLUX HDA holds: its node types are named flux_* (Sop/flux_importer...).
FLUX_TYPE_MARK = b"/flux_"


class HdaBuild(NamedTuple):
    """One FLUX HDA: its builder ("module:function"), output file, hou category expression and node type."""

    target: str
    filename: str
    category: str
    type_name: str


# In build order: the LOP importer reads the SOP definition built before it.
HDA_BUILDS: tuple[HdaBuild, ...] = (
    HdaBuild("flux_importer_hda:build_hda", "flux_importer.hda", "hou.sopNodeTypeCategory()", "flux_importer"),
    HdaBuild("flux_importer_lop_hda:build_hda", "flux_importer_lop.hda", "hou.lopNodeTypeCategory()", "flux_importer"),
    HdaBuild("flux_exporter_hda:build_hda", "flux_exporter.hda", "hou.sopNodeTypeCategory()", "flux_exporter"),
    HdaBuild("flux_exporter_hda:build_hda_lop", "flux_exporter_lop.hda", "hou.lopNodeTypeCategory()", "flux_exporter"),
    HdaBuild("flux_exporter_hda:build_hda_obj", "flux_exporter_obj.hda", "hou.objNodeTypeCategory()", "flux_exporter"),
    HdaBuild("flux_anim_hda:build_hda", "flux_anim.hda", "hou.lopNodeTypeCategory()", "flux_anim"),
    HdaBuild("flux_lighting_hda:build_hda", "flux_lighting.hda", "hou.lopNodeTypeCategory()", "flux_lighting"),
    HdaBuild("flux_shot_switch_hda:build_hda", "flux_shot.hda", "hou.lopNodeTypeCategory()", "flux_shot"),
    HdaBuild("flux_render_hda:build_hda", "flux_render.hda", "hou.lopNodeTypeCategory()", "flux_render"),
    HdaBuild(
        "flux_render_submit_hda:build_hda", "flux_render_submit.hda", "hou.lopNodeTypeCategory()", "flux_render_submit"
    ),
    HdaBuild("flux_sequence_hda:build_hda", "flux_sequence.hda", "hou.lopNodeTypeCategory()", "flux_sequence"),
    HdaBuild("flux_crowd_hda:build_hda", "flux_crowd.hda", "hou.lopNodeTypeCategory()", "flux_crowd"),
    HdaBuild("flux_work_hda:build_hda", "flux_work.hda", "hou.sopNodeTypeCategory()", "flux_work"),
    HdaBuild("flux_work_hda:build_hda_lop", "flux_work_lop.hda", "hou.lopNodeTypeCategory()", "flux_work"),
    HdaBuild("flux_unreal_live_hda:build_hda", "flux_unreal_live.hda", "hou.lopNodeTypeCategory()", "flux_unreal_live"),
)


def hda_filenames() -> set[str]:
    """The file name of every FLUX HDA."""
    return {build.filename for build in HDA_BUILDS}


def preferred_notes(rows: Sequence[dict[str, object]]) -> list[str]:
    """One note per HDA whose new definition is not the active one, or that left other copies aside."""
    notes: list[str] = []
    for row in rows:
        if not row.get("ok"):
            notes.append(f"{row.get('type')} : {row.get('error') or 'ancienne definition active'}")
            continue
        others = row.get("others")
        if isinstance(others, list) and others:
            ignored = ", ".join(str(path) for path in cast("list[object]", others))
            notes.append(f"{row.get('type')} : autre(s) copie(s) ignoree(s) {ignored}")
    return notes


def build_message(built_count: int, target: str, failed: Sequence[str], notes: Sequence[str]) -> str:
    """The message of a live build: how many HDAs, where, then every failure and note."""
    message = f"HDAs construits ({built_count}) -> {target}"
    if failed:
        message += " | ECHEC : " + " ; ".join(failed)
    if notes:
        message += " | " + " ; ".join(notes)
    return message


# Houdini reads its shelf files at startup only: an open session kept the old FLUX shelf after a reinstall
# (2026-10-10). Reloaded in place in each session whose user pref dir holds the installed file.
RELOAD_SHELF_CODE = """
import os
_dir = os.path.dirname(os.path.dirname(_FLUX_SHELF))
_mine = os.path.normcase(os.path.abspath(hou.homeHoudiniDirectory())) == os.path.normcase(os.path.abspath(_dir))
if _mine:
    hou.shelves.loadFile(_FLUX_SHELF)
result = _mine
"""

# Makes the definition FLUX just wrote the one Houdini uses. Without it, an older definition of the same node type
# (another otls dir, a copy embedded in the .hip, a package path) stays active and the rebuild "changes nothing"
# (2026-09-25: FLUX Lighting still empty after a reinstall).
PREFER_CODE = """
import os
_report = []
for _cat_expr, _name, _path in _FLUX_EXPECTED:
    _cat = eval(_cat_expr)
    _t = hou.nodeType(_cat, _name)
    _row = {"type": _cat.name() + "/" + _name, "file": _path, "ok": False, "others": []}
    if _t is None:
        _row["error"] = "type absent"
        _report.append(_row)
        continue
    _mine = None
    for _d in _t.allInstalledDefinitions():
        _lib = _d.libraryFilePath()
        if os.path.normcase(os.path.abspath(_lib)) == os.path.normcase(os.path.abspath(_path)):
            _mine = _d
        else:
            _row["others"].append(_lib)
    if _mine is None:
        _row["error"] = "definition FLUX non chargee"
    else:
        try:
            _mine.setIsPreferred(True)
        except Exception as _exc:
            _row["error"] = "preferred: " + str(_exc)
        _cur = _t.definition()
        _row["ok"] = _cur is not None and _cur.libraryFilePath() == _mine.libraryFilePath()
        _row["instances"] = len(_t.instances())
    _report.append(_row)
result = _report
"""

# Which FLUX node types this session lacks, and which prefs it reads.
MISSING_TYPES_CODE = """
_missing = []
for _cat_expr, _name, _file in _FLUX_TYPES:
    if hou.nodeType(eval(_cat_expr), _name) is None:
        _missing.append(_file)
result = {"home": hou.homeHoudiniDirectory(),
          "version": "%d.%d" % hou.applicationVersion()[:2],
          "missing": _missing}
"""

# The prefs folder and version of the running Houdini.
ACTIVE_PREFS_CODE = 'result = [hou.homeHoudiniDirectory(), "%d.%d" % hou.applicationVersion()[:2]]'

# The open Houdini stops using HDA files FLUX just deleted.
FORGET_CODE = """
_gone = %r
import os
_n = lambda p: os.path.normcase(os.path.abspath(p))
for _f in hou.hda.loadedFiles():
    if _n(_f) in {_n(p) for p in _gone}:
        try:
            hou.hda.uninstallFile(_f, change_oplibraries_file=False)
        except Exception:
            pass
result = True
"""


def reload_shelf_code(shelf_file: str) -> str:
    """The script that reloads *shelf_file* in a session reading that prefs folder."""
    return f"_FLUX_SHELF = {shelf_file.replace(chr(92), '/')!r}\n" + RELOAD_SHELF_CODE


def prefer_code(expected: Sequence[tuple[str, str, str]]) -> str:
    """The script that makes the (category, type, file) definitions just written the active ones."""
    return f"_FLUX_EXPECTED = {list(expected)!r}\n" + PREFER_CODE


def missing_types_code() -> str:
    """The script that lists the FLUX HDA files whose node type the session lacks."""
    types = [(build.category, build.type_name, build.filename) for build in HDA_BUILDS]
    return f"_FLUX_TYPES = {types!r}\n" + MISSING_TYPES_CODE


def forget_code(paths: Sequence[str]) -> str:
    """The script that uninstalls the deleted HDA *paths* from the open session."""
    backslash = chr(92)
    return FORGET_CODE % [path.replace(backslash, "/") for path in paths]
