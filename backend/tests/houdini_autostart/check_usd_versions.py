"""Prove in Houdini that a scene keeps its USD versions: `py check_usd_versions.py HOUDINI_FOLDER`, from backend/.

FLUX is installed in preferences of its own, so those of the user are not touched. Not found by unittest: it needs a
licence of Houdini.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

LAYER = '#usda 1.0\n(\n    defaultPrim = "hero"\n)\ndef Xform "hero"\n{{\n    custom string version = "{version}"\n}}\n'
POINTER = """#usda 1.0
(
    customLayerData = {{
        dictionary flux = {{
            string target = "../{version}/hero_{version}.usda"
        }}
    }}
    defaultPrim = "hero"
    subLayers = [@../{version}/hero_{version}.usda@]
)
"""
SHOT = '#usda 1.0\ndef "hero" (\n    references = @../model/live/hero_live.usda@\n)\n{\n}\n'


def main() -> int:
    houdini = Path(sys.argv[1])
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        prefs = Path(folder) / houdini_prefs_name(houdini)
        _install(prefs)
        environment = {**os.environ, "PYTHONNOUSERSITE": "1", "HOUDINI_USER_PREF_DIR": str(prefs)}
        command = [str(houdini / "bin" / "hython.exe"), __file__, "inside", str(prefs / "scripts"), folder]
        return subprocess.run(command, env=environment, check=False).returncode


def houdini_prefs_name(houdini: Path) -> str:
    major_minor = houdini.name.split()[-1].rsplit(".", 1)[0]
    return f"houdini{major_minor}"


def _install(prefs: Path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from dcc.houdini import autostart

    autostart._deploy_scripts(prefs / "scripts")
    assert autostart.install_resolver(prefs)


def _check_inside(scripts: str, folder: Path) -> int:
    sys.path.insert(0, scripts)
    import flux_usd_versions as versions
    import hou

    results: list[bool] = []

    def expect(label: str, wanted: object, found: object) -> None:
        results.append(wanted == found)
        print("PASS" if results[-1] else "FAIL", label, "" if results[-1] else f": {found}, expected {wanted}")

    def shown() -> str:
        attribute = hou.node("/stage/out").stage().GetPrimAtPath("/hero").GetAttribute("version")
        return attribute.Get() if attribute else "nothing"

    first, second = str(folder / "scene_v001.hip"), str(folder / "scene_v002.hip")
    _publish(folder, "v001")
    (folder / "shot").mkdir()
    (folder / "shot/shot.usda").write_text(SHOT, encoding="utf-8")
    versions.watch_scenes()
    expect("the resolver is loaded from the preferences", True, versions.has_resolver())

    stage = hou.node("/stage") or hou.node("/").createNode("lopnet", "stage")
    read = stage.createNode("sublayer")
    read.parm("filepath1").set((folder / "shot/shot.usda").as_posix())
    out = stage.createNode("null", "out")
    out.setInput(0, read)
    out.setDisplayFlag(True)
    hou.hipFile.save(first)
    report = versions.freeze_scene()
    expect("one file frozen", ["hero_v001.usda"], [version.name for version in report.pins.values()])

    _publish(folder, "v002")
    hou.hipFile.load(first, suppress_save_prompt=True)
    expect("a frozen scene ignores the new publish", "v001", shown())
    hou.hipFile.save(second)
    hou.hipFile.clear(suppress_save_prompt=True)
    expect("a new scene has no frozen version", "", os.environ["FLUX_USD_PINS"])
    hou.hipFile.load(second, suppress_save_prompt=True)
    expect("saved under another name, it keeps them", "v001", shown())

    versions.update_scene()
    expect("updated without a restart", "v002", shown())
    _publish(folder, "v003")
    hou.hipFile.load(second, suppress_save_prompt=True)
    expect("the update is kept", "v002", shown())
    hou.hipFile.load(first, suppress_save_prompt=True)
    expect("the other scene did not move", "v001", shown())
    versions.release_scene()
    hou.hipFile.load(first, suppress_save_prompt=True)
    expect("released, it follows live", "v003", shown())

    (folder / "model/v002/hero_v002.usda").unlink()
    hou.hipFile.load(second, suppress_save_prompt=True)
    expect("a missing version is not replaced by live", "nothing", shown())
    return int(not all(results))


def _publish(folder: Path, version: str) -> None:
    for name, text in {f"{version}/hero_{version}.usda": LAYER, "live/hero_live.usda": POINTER}.items():
        file = folder / "model" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text.format(version=version), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(_check_inside(sys.argv[2], Path(sys.argv[3])) if sys.argv[1] == "inside" else main())