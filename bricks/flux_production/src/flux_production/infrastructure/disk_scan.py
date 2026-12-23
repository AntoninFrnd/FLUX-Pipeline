"""Find the assets and shots that exist on disk, published or not yet.

Publish events are enough for what an artist already published, but an asset or a shot can exist on disk
(folders made by the folder manager) without any publish: the artist still expects it in the Production tab.
This walks the ADR 0097 trees and returns what reconcile then adopts:

    assets/{type}/{name}/{step}/{task}/...
    shots/[{ep}/]{seq}/{shot}/{step}/{task}/...

Rules: a step counts only when its folder has at least one child (the artist's "a task shows up when its folder
is not empty"); its tasks are its child folders. A folder whose name is not a valid value ("My step", made in the
Explorer) or is reserved (usd/, work/, last/, v001/, and ref/ below a step) is never a step or a task: nothing could
be published in it.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from flux_naming.constants import ASSETS_DIR, RESERVED_DIRS, RESERVED_TASK_DIRS, SHOTS_DIR
from flux_naming.naming import is_token_folder

from flux_production.core.ports import Tokens

# Asset / shot folders are listed concurrently: on the share each listing waits a network round trip, so a
# few threads cut the scan time without more requests. No thread starts before the first scan.
SCAN_THREADS = 8
_POOL = ThreadPoolExecutor(max_workers=SCAN_THREADS, thread_name_prefix="flux-disk-scan")

Found = dict[str, Any]


def scan_project_assets(project_path: Path, tokens: Tokens) -> list[Found]:
    """Every asset folder under assets/{type}/ for the project's type tokens.

    One dict per asset: {"type": "char", "name": "utah", "steps": [{"step": "geo", "tasks": ["modeling"]}]}.
    """
    found: list[Found] = []
    for type_ in tokens.get("type", []):
        type_dir = Path(project_path) / ASSETS_DIR / type_
        asset_dirs = [folder for folder in _subdirs(type_dir) if folder.name not in RESERVED_DIRS]
        for asset_dir, steps in zip(asset_dirs, _POOL.map(_entity_steps, asset_dirs), strict=True):
            found.append({"type": type_, "name": asset_dir.name, "steps": steps})
    return found


def scan_project_shots(project_path: Path, tokens: Tokens) -> list[Found]:
    """Every sequence and shot folder under shots/[{ep}/].

    A folder right under shots/ is an episode when it is an ``ep`` token, else a sequence. One dict per sequence
    (shot None, listed even without shots) and one per shot:
    {"seq": "010", "shot": "0020", "steps": [{"step": "anim", "tasks": ["blocking"]}]}.
    """
    found: list[Found] = []
    for seq_dir in _sequence_dirs(Path(project_path), set(tokens.get("ep", []))):
        found.append({"seq": seq_dir.name, "shot": None, "steps": []})
        shot_dirs = [folder for folder in _subdirs(seq_dir) if folder.name.isdigit()]
        for shot_dir, steps in zip(shot_dirs, _POOL.map(_entity_steps, shot_dirs), strict=True):
            found.append({"seq": seq_dir.name, "shot": shot_dir.name, "steps": steps})
    return found


def _sequence_dirs(project_path: Path, episodes: set[str]) -> list[Path]:
    sequences: list[Path] = []
    for top in _subdirs(project_path / SHOTS_DIR):
        if top.name in RESERVED_DIRS:
            continue
        if top.name in episodes:
            sequences += [folder for folder in _subdirs(top) if folder.name.isdigit()]
        elif top.name.isdigit():
            sequences.append(top)
    return sequences


def _entity_steps(entity_dir: Path) -> list[Found]:
    """The non-empty step folders of an asset / shot folder, with their task folders."""
    steps: list[Found] = []
    for step_dir in _subdirs(entity_dir):
        if not is_token_folder(step_dir.name, RESERVED_DIRS):
            continue
        has_child, task_dirs = _listing(step_dir)
        if not has_child:
            continue
        tasks = [folder.name for folder in task_dirs if is_token_folder(folder.name, RESERVED_TASK_DIRS)]
        steps.append({"step": step_dir.name, "tasks": tasks})
    return steps


def _listing(root: Path) -> tuple[bool, list[Path]]:
    """(has any child, child folders sorted by name) of *root*, in one listing.

    os.scandir, not Path.iterdir + is_dir: on Windows the listing already carries the entry type, so a folder
    costs one network round trip on the share instead of one per child (2026-10-22).
    """
    try:
        with os.scandir(root) as iterator:
            entries = list(iterator)
    except OSError:
        return False, []

    folders: list[Path] = []
    for entry in entries:
        try:
            if entry.is_dir():
                folders.append(Path(entry.path))
        except OSError:
            continue
    return bool(entries), sorted(folders, key=lambda folder: folder.name.lower())


def _subdirs(root: Path) -> list[Path]:
    return _listing(root)[1]
