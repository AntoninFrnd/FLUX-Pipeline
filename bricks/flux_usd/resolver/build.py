"""Compile the resolver for one Houdini: `py build.py "C:/Program Files/Side Effects Software/Houdini 22.0.474" FOLDER`.

FOLDER receives the library and its plugInfo.json; put it in PXR_PLUGINPATH_NAME to load it. Needs the C++ tools of
Visual Studio 2022, whose installer brings CMake too. Maya ships no USD headers: it opens the live versions.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

_SOURCE = Path(__file__).resolve().parent
_VSWHERE = Path("C:/Program Files (x86)/Microsoft Visual Studio/Installer/vswhere.exe")
_GENERATOR = ["-G", "Visual Studio 17 2022", "-A", "x64"]


def main() -> int:
    """Run the build; returns the exit code of the compiler."""
    parser = argparse.ArgumentParser(description="Compile the USD resolver of FLUX.")
    parser.add_argument("houdini", type=Path, help="the folder of Houdini")
    parser.add_argument("folder", type=Path, help="where the plug-in is written")
    arguments = parser.parse_args()

    environment = {**os.environ, "HFS": arguments.houdini.as_posix()}
    cmake = str(_find_cmake())
    install = f"-DCMAKE_INSTALL_PREFIX={arguments.folder.resolve().as_posix()}"
    with tempfile.TemporaryDirectory() as work:
        prepare = [cmake, "-S", str(_SOURCE), "-B", work, *_GENERATOR, install]
        compile_ = [cmake, "--build", work, "--config", "Release"]
        for command in (prepare, compile_):
            code = subprocess.run(command, env=environment, check=False).returncode
            if code:
                return code
    return 0


def _find_cmake() -> Path:
    query = [str(_VSWHERE), "-products", "*", "-latest", "-find", "**/CMake/bin/cmake.exe"]
    found = subprocess.run(query, capture_output=True, text=True, check=True).stdout.splitlines()
    if not found:
        raise SystemExit("The C++ tools of Visual Studio 2022, with CMake, are needed")
    return Path(found[0])


if __name__ == "__main__":
    sys.exit(main())
