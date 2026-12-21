"""Run a script in an ISOLATED hython process, never the artist's live Houdini.

The generation scripts do hou.hipFile.load() + save(): run in a connected Houdini they would replace the scene the
artist has open (the "creating a shot wiped my open Houdini scene" bug), and creating a usdrender ROP in a live
Houdini crashed it once (ADR 0021). No hython = {"ok": False}, never an exception.
"""

from __future__ import annotations

import contextlib
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path
from typing import cast

from flux_folders.core.ports import JsonObject

RESULT_MARKER = "FLUX_HIP_RESULT:"
TIMEOUT_SECONDS = 300
CREATE_NO_WINDOW = 0x08000000
STDERR_TAIL = 500


def run_offline(hython: Path | None, script: str) -> JsonObject:
    """Run *script* through *hython* and return the dict it assigned to `result` ({"ok": bool, ...})."""
    if not hython:
        return {"ok": False, "error": "hython not found"}

    script_file: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as handle:
            # A parseable marker on stdout carries the outcome back.
            handle.write(script + f"\nprint({RESULT_MARKER!r} + __import__('json').dumps(result))\n")
            script_file = handle.name

        creation_flags = CREATE_NO_WINDOW if platform.system() == "Windows" else 0
        process = subprocess.run(
            [str(hython), script_file],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
            creationflags=creation_flags,
        )
        for line in process.stdout.splitlines():
            if line.startswith(RESULT_MARKER):
                return cast("JsonObject", json.loads(line[len(RESULT_MARKER) :]))
        return {
            "ok": False,
            "error": f"hython gave no result (rc={process.returncode}): {process.stderr[-STDERR_TAIL:]}",
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "hython timed out"}
    except Exception as exc:  # noqa: BLE001  process boundary: a failed run only reports
        return {"ok": False, "error": str(exc)}
    finally:
        if script_file:
            _remove_quietly(script_file)


def hython_name() -> str:
    """hython's executable name on this machine."""
    return "hython.exe" if platform.system() == "Windows" else "hython"


def _remove_quietly(path: str) -> None:
    with contextlib.suppress(OSError):
        os.unlink(path)
