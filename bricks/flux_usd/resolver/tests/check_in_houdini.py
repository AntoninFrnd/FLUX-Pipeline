"""Prove the compiled resolver in Houdini: `py check_in_houdini.py HOUDINI_FOLDER PLUGIN_FOLDER`.

The same shot is opened without the plug-in, with it, with pins, and with a missing version.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

_LAYER = (
    '#usda 1.0\n(\n    defaultPrim = "hero"\n)\ndef Xform "hero"\n{{\n    custom string version = "{version}"\n}}\n'
)
_POINTER = '#usda 1.0\n(\n    defaultPrim = "hero"\n    subLayers = [@../v002/hero_v002.usda@]\n)\n'
_SHOT = '#usda 1.0\ndef "hero" (\n    references = @../model/live/hero_live.usda@\n)\n{\n}\n'
_OPEN = (
    "import sys; from pxr import Ar, Usd; stage = Usd.Stage.Open(sys.argv[1]);"
    "value = stage.GetPrimAtPath('/hero').GetAttribute('version');"
    "print('RESULT', type(Ar.GetUnderlyingResolver()).__name__, value.Get() if value else 'nothing')"
)


def main() -> int:
    """Run the four cases; returns 1 when one differs from what is expected."""
    hython = Path(sys.argv[1]) / "bin" / "hython.exe"
    plugin = Path(sys.argv[2]).resolve()
    with tempfile.TemporaryDirectory() as folder:
        shot, pins, missing = _write_project(Path(folder))
        cases = [
            ("without the resolver", {}, "v002"),
            ("no pins", {"PXR_PLUGINPATH_NAME": str(plugin)}, "v002"),
            ("pinned", {"PXR_PLUGINPATH_NAME": str(plugin), "FLUX_USD_PINS": str(pins)}, "v001"),
            ("missing version", {"PXR_PLUGINPATH_NAME": str(plugin), "FLUX_USD_PINS": str(missing)}, "nothing"),
        ]
        running = [(name, expected, _open(hython, shot, extra)) for name, extra, expected in cases]
        results = [_report(name, expected, process) for name, expected, process in running]
    return int(not all(results))


def _write_project(folder: Path) -> tuple[Path, Path, Path]:
    for name, text in {
        "model/v001/hero_v001.usda": _LAYER.format(version="v001"),
        "model/v002/hero_v002.usda": _LAYER.format(version="v002"),
        "model/live/hero_live.usda": _POINTER,
        "shot/shot.usda": _SHOT,
        "shot/pins.json": _pins("v001"),
        "shot/missing.json": _pins("v009"),
    }.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    return folder / "shot/shot.usda", folder / "shot/pins.json", folder / "shot/missing.json"


def _pins(version: str) -> str:
    return json.dumps({"pins": {"../model/live/hero_live.usda": f"../model/{version}/hero_{version}.usda"}})


def _open(hython: Path, shot: Path, extra: dict[str, str]) -> subprocess.Popen[str]:
    environment = {**os.environ, "PYTHONNOUSERSITE": "1", **extra}
    return subprocess.Popen(
        [str(hython), "-c", _OPEN, str(shot)],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _report(name: str, expected: str, process: subprocess.Popen[str]) -> bool:
    output = process.communicate()[0]
    passed = any(line.startswith("RESULT") and line.split()[-1] == expected for line in output.splitlines())
    sys.stdout.write(f"{'PASS' if passed else 'FAIL'} {name}, expected {expected}\n{output}\n")
    return passed


if __name__ == "__main__":
    sys.exit(main())
