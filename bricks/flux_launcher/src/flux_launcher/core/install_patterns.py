"""Where DCCs are installed on Windows: launcher keys, exe glob patterns, override variables, version order.

Pure data and rules: the folders to search are given (Program Files roots, local app data), nothing is read
from the machine here. Patterns come in priority groups: an earlier group wins over a later one (the Adobe
Painter over an old Allegorithmic one), and inside a group the newest version wins (version_key).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import PureWindowsPath

# Launcher key (lowercase, what the app and the Flows use) -> install name (patterns, override variable).
INSTALL_NAMES: dict[str, str] = {
    "maya": "Maya",
    "houdini": "Houdini",
    "nuke": "Nuke",
    "substance_painter": "SubstanceP",
    "substance_designer": "SubstanceD",
    "zbrush": "ZBrush",
    "marvelous": "Marvelous",
    "photoshop": "Photoshop",
    "mari": "Mari",
    "unreal": "Unreal",
    "blender": "Blender",
}

LAUNCHER_KEYS: frozenset[str] = frozenset(INSTALL_NAMES)

# FLUX_<NAME>_EXE naming an existing file is the only candidate of that DCC (Rez, school machines).
EXE_OVERRIDE_VARIABLES: dict[str, str] = {
    "Maya": "FLUX_MAYA_EXE",
    "Houdini": "FLUX_HOUDINI_EXE",
    "Nuke": "FLUX_NUKE_EXE",
    "SubstanceP": "FLUX_SUBSTANCE_PAINTER_EXE",
    "SubstanceD": "FLUX_SUBSTANCE_DESIGNER_EXE",
    "ZBrush": "FLUX_ZBRUSH_EXE",
    "Marvelous": "FLUX_MARVELOUS_EXE",
    "Photoshop": "FLUX_PHOTOSHOP_EXE",
    "Mari": "FLUX_MARI_EXE",
    "Unreal": "FLUX_UNREAL_EXE",
    "Blender": "FLUX_BLENDER_EXE",
}

_NUMBERS = re.compile(r"\d+")
# Digits of a folder name that are no version: "Substance 3D Painter", "Program Files (x86)".
_NOT_A_VERSION = re.compile(r"3D\b|\(x86\)", re.IGNORECASE)
_UNREAL_FOLDER = re.compile(r"[\\/]UE_([\d.]+)[\\/]", re.IGNORECASE)


def program_files_roots(environ: Mapping[str, str]) -> list[str]:
    """Every Program Files root named by *environ*, deduplicated, 64-bit first.

    %ProgramFiles% is "Program Files (x86)" for a 32-bit process, so %ProgramW6432% is read too.
    """
    program_files = environ.get("PROGRAMFILES", r"C:\Program Files")
    candidates = [
        environ.get("PROGRAMW6432") or "",
        program_files,
        environ.get("PROGRAMFILES(X86)") or rf"{program_files} (x86)",
    ]

    roots: list[str] = []
    seen: set[str] = set()
    for root in candidates:
        if root and root.lower() not in seen:
            seen.add(root.lower())
            roots.append(root)
    return roots


def pattern_groups(environ: Mapping[str, str]) -> dict[str, list[list[str]]]:
    """Exe glob patterns per install name, in priority groups, on every Program Files root of *environ*."""
    roots = program_files_roots(environ)
    program_files = environ.get("PROGRAMFILES", r"C:\Program Files")
    program_files_x86 = environ.get("PROGRAMFILES(X86)", rf"{program_files} (x86)")
    local_app_data = environ.get("LOCALAPPDATA", rf"{environ.get('USERPROFILE', '~')}\AppData\Local")
    templates = _pattern_templates(program_files_x86, local_app_data)

    groups: dict[str, list[list[str]]] = {}
    for name, template_groups in templates.items():
        groups[name] = []
        for template_group in template_groups:
            # A pattern outside Program Files (Steam, local app data) would come out once per root.
            expanded: list[str] = []
            for root in roots:
                for template in template_group:
                    expanded.append(template.replace("{pf}", root))
            groups[name].append(list(dict.fromkeys(expanded)))
    return groups


def version_key(path: str) -> tuple[int, ...]:
    """Sort key of an install: the numbers of the deepest folder holding digits.

    Maya2025 -> (2025,), "Houdini 20.5.332" -> (20, 5, 332), Nuke15.1v3 -> (15, 1, 3).
    Unreal reads UE_5.6 (its exe folder, Win64, would tie every version).
    """
    unreal = _UNREAL_FOLDER.search(path)
    if unreal:
        return tuple(int(number) for number in _NUMBERS.findall(unreal.group(1)))

    for part in reversed(PureWindowsPath(path).parent.parts):
        numbers = _NUMBERS.findall(_NOT_A_VERSION.sub("", part))
        if numbers:
            return tuple(int(number) for number in numbers)
    return ()


def version_name(path: str) -> str:
    """The version of an install as people write it ("2025", "22.0.474"); "" when its folders name none."""
    return ".".join(str(number) for number in version_key(path))


def _pattern_templates(program_files_x86: str, local_app_data: str) -> dict[str, list[list[str]]]:
    """Patterns per install name; {pf} is replaced by each Program Files root."""
    steam = rf"{program_files_x86}\Steam\steamapps\common"
    return {
        "Maya": [[r"{pf}\Autodesk\Maya*\bin\maya.exe"]],
        # houdini.exe is SideFX's generic launcher (picks the licence); houdinifx.exe for installs without it.
        "Houdini": [
            [
                r"{pf}\Side Effects Software\Houdini*\bin\houdini.exe",
                r"{pf}\Side Effects Software\Houdini*\bin\houdinifx.exe",
            ]
        ],
        # [0-9] leaves out NukeCrashFeedback.
        "Nuke": [[r"{pf}\Nuke[0-9]*\Nuke[0-9]*.exe"]],
        "SubstanceP": [
            [r"{pf}\Adobe\Adobe Substance 3D Painter*\Adobe Substance 3D Painter.exe"],
            [rf"{steam}\Substance 3D Painter*\Adobe Substance 3D Painter.exe"],
            [r"{pf}\Allegorithmic\Substance Painter*\Substance Painter.exe"],
        ],
        "SubstanceD": [
            [r"{pf}\Adobe\Adobe Substance 3D Designer*\Adobe Substance 3D Designer.exe"],
            [rf"{steam}\Substance 3D Designer*\Adobe Substance 3D Designer.exe"],
            [r"{pf}\Allegorithmic\Substance Designer*\Substance Designer.exe"],
        ],
        "ZBrush": [[r"{pf}\Maxon ZBrush*\ZBrush.exe", rf"{program_files_x86}\Maxon ZBrush*\ZBrush.exe"]],
        # School Enterprise build first, then the CLO-SET personal installs.
        "Marvelous": [
            [r"{pf}\Marvelous Designer*\MarvelousDesigner*.exe"],
            [r"{pf}\CLO-SET\MarvelousDesigner*\MarvelousDesigner*.exe"],
            [r"{pf}\CLO Virtual Fashion\MarvelousDesigner*\MarvelousDesigner*.exe"],
        ],
        # One group: "Adobe Photoshop 2025" beats "Adobe Photoshop CC 2019" wherever it is.
        "Photoshop": [
            [r"{pf}\Adobe\Adobe Photoshop*\Photoshop.exe", rf"{local_app_data}\Adobe\Adobe Photoshop*\Photoshop.exe"]
        ],
        "Mari": [[r"{pf}\Mari*\Bundle\bin\Mari*.exe"]],
        # blender-launcher.exe opens the same Blender without its console window.
        "Blender": [
            [
                r"{pf}\Blender Foundation\Blender*\blender-launcher.exe",
                r"{pf}\Blender Foundation\Blender*\blender.exe",
            ]
        ],
        # Epic Games Launcher default folder; other drives come from its LauncherInstalled.dat.
        "Unreal": [[r"{pf}\Epic Games\UE_*\Engine\Binaries\Win64\UnrealEditor.exe"]],
    }
