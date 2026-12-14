"""Where Keyframe installs itself on Windows: a Keyframe* folder of Program Files (x86 too) or LOCALAPPDATA."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

# Pro first: the external API only exists there.
EXE_NAMES = ("KeyframePro.exe", "KeyframeMPX.exe", "KeyframeMP.exe")

# Environment variable of each install root, and its usual value when the variable is missing.
_ROOT_VARIABLES = (
    ("ProgramFiles", r"C:\Program Files"),
    ("ProgramFiles(x86)", r"C:\Program Files (x86)"),
    ("LOCALAPPDATA", ""),
)


def find_installed(environment: Mapping[str, str]) -> Path | None:
    """The Keyframe exe of the newest Keyframe* folder under the install roots of *environment*, or None."""
    for root in _install_roots(environment):
        for folder in sorted(root.glob("Keyframe*"), reverse=True):
            exe = _exe_in(folder)
            if exe is not None:
                return exe

    return None


def _install_roots(environment: Mapping[str, str]) -> list[Path]:
    roots: list[Path] = []
    for variable, default in _ROOT_VARIABLES:
        value = environment.get(variable, default)
        if value and Path(value).is_dir():
            roots.append(Path(value))

    return roots


def _exe_in(folder: Path) -> Path | None:
    for name in EXE_NAMES:
        for candidate in (folder / "bin" / name, folder / name):
            if candidate.is_file():
                return candidate

    return None
