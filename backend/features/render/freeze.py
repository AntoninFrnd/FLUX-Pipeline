"""Freeze LAST -> vNNN before a farm submission (ADR 0009 / 0017).

The farm must only read immutable vNNN files: a LAST pointer can move while a
job renders, and the frames would then mix two versions.

  * Shot: regenerate the shot stage with frozen=True (shot_stage.write_stage
    writes vNNN paths instead of LAST for every department layer and asset).
  * Any USD: a LAST pointer picked by the user is replaced by its vNNN.

Then the whole dependency closure is audited (UsdUtils.ComputeAllDependencies):
LAST pointers still reachable deeper (a department vNNN that references an
asset LAST) and unresolved paths are reported as warnings, never blocking.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any, Dict, List

from core.constants import LAST_LABEL
from core.logger import get_logger

log = get_logger(__name__)

_VERSION_DIR = re.compile(r"^v(\d{3,})$")
RENDER_STEP = "render"


def is_last_pointer(path: Path) -> bool:
    """last/<base>_last<ext> (ADR 0097): the folder and the suffix, never a substring of the name."""
    path = Path(path)
    return path.parent.name == LAST_LABEL and path.stem.endswith(f"_{LAST_LABEL}")


def resolve_last(path: Path) -> Path:
    """The vNNN a LAST pointer targets (the file itself when it is not a pointer)."""
    from core.publish_store.last_pointer import read_layer_flux

    path = Path(path)
    if not is_last_pointer(path):
        return path
    target = (read_layer_flux(path) or {}).get("target")
    if target:
        cand = path.parent / target
        if cand.is_file():
            return cand
    return path


def audit_dependencies(usd_path: Path) -> Dict[str, List[str]]:
    """{"layers", "last_pointers", "unresolved"} of the full dependency closure."""
    from pxr import UsdUtils

    layers, _assets, unresolved = UsdUtils.ComputeAllDependencies(str(usd_path))
    paths = [layer.realPath or layer.identifier for layer in layers]
    return {
        "layers": paths,
        "last_pointers": [p for p in paths if is_last_pointer(Path(p))],
        "unresolved": list(unresolved),
    }


def _warnings(audit: Dict[str, List[str]]) -> List[str]:
    out = [f"LAST encore lu par le rendu (non fige) : {p}" for p in audit["last_pointers"]]
    out += [f"Fichier introuvable : {p}" for p in audit["unresolved"]]
    return out


def freeze_usd(usd_path: Path, *, freeze: bool = True) -> Dict[str, Any]:
    """Pick the vNNN behind a LAST pointer, then audit what the job will read."""
    usd_path = Path(usd_path)
    frozen = resolve_last(usd_path) if freeze else usd_path
    if freeze and frozen == usd_path and is_last_pointer(usd_path):
        log.warning("LAST pointer without a readable target: %s", usd_path)
    audit = audit_dependencies(frozen)
    return {"usd": str(frozen), "frozen": not is_last_pointer(frozen),
            "audit": audit, "warnings": _warnings(audit)}


def freeze_shot(project_path: Path, seq: str, shot: str, *, user: str = "", freeze: bool = True) -> Dict[str, Any]:
    """Shot stage to render: a frozen stage version (default) or the current LAST."""
    from features.usd import api as usd_api

    if freeze:
        result = usd_api.write_stage(project_path, seq, shot, user=user, frozen=True)
        entry = result.get("entry")
        if entry is None:
            raise FileNotFoundError(f"Pas de stage pour le shot {seq}/{shot}")
        audit = audit_dependencies(Path(entry))
        return {"usd": str(entry), "version": result.get("version"), "frozen": True,
                "audit": audit, "warnings": list(result.get("warnings") or []) + _warnings(audit)}
    last = usd_api.shot_last_file(project_path, seq, shot)
    if not last.is_file():
        raise FileNotFoundError(f"Pas de stage pour le shot {seq}/{shot}")
    audit = audit_dependencies(last)
    return {"usd": str(last), "version": None, "frozen": False, "audit": audit, "warnings": _warnings(audit)}


def live_shot(project_path: Path, seq: str, shot: str, *, user: str = "") -> Dict:
    """Shot stage still reading LAST, regenerated now (casting and departments as at the click).

    For a scheduled job frozen when it starts: the blade replaces its LAST paths then
    (blade/flux_freeze_at_start.py). A version, not the shot LAST: that pointer may target a
    frozen stage written by an earlier submit.
    """
    from features.usd import api as usd_api

    result = usd_api.write_stage(project_path, seq, shot, user=user, frozen=False)
    entry = result.get("entry")
    if entry is None:
        raise FileNotFoundError(f"Pas de stage pour le shot {seq}/{shot}")
    return {"usd": str(entry), "version": result.get("version"), "frozen": False,
            "audit": {}, "warnings": list(result.get("warnings") or [])}


FREEZE_AT_START_SCRIPT = Path(__file__).resolve().parent / "blade" / "flux_freeze_at_start.py"


def copy_freeze_script(job_dir: Path) -> Path:
    """Copy the blade freeze script into the job folder: the job never depends on this FLUX install."""
    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    target = job_dir / FREEZE_AT_START_SCRIPT.name
    shutil.copyfile(FREEZE_AT_START_SCRIPT, target)
    return target


def publish_folder(usd_path: Path) -> Path:
    """Publish folder of a published USD: the parent of its last/ or vNNN/ folder, else its own folder."""
    parent = Path(usd_path).parent
    if parent.name == LAST_LABEL or _VERSION_DIR.match(parent.name):
        return parent.parent
    return parent


def shot_render_folder(project_path: Path, seq: str, shot: str) -> Path:
    """shots/[ep/]seq/shot/render/{render task}/main: the folder of the shot's render vNNN/ (ADR 0097 step
    layout, 2026-12-03), so a step / task scan of the shot never sees a render version as a task."""
    from core.tokens_store import load_tokens
    from flux_naming import layout
    from flux_naming.tokens import default_task, ep_of_seq

    tokens = load_tokens(Path(project_path)) or {}
    return layout.variant_dir(project_path, {
        "seq": seq, "shot": shot, "ep": ep_of_seq(tokens, seq),
        "step": RENDER_STEP, "task": default_task(tokens, RENDER_STEP, is_shot=True)})


def usd_render_folder(usd_path: Path) -> Path:
    """{publish folder}/render: the folder of the render vNNN/ of a USD picked by path."""
    return publish_folder(usd_path) / RENDER_STEP


def next_render_dir(folder: Path) -> Path:
    """{folder}/vNNN, next free version (flat folder, no per-format subfolder)."""
    root = Path(folder)
    used = [int(m.group(1)) for p in root.glob("v*") if p.is_dir() and (m := _VERSION_DIR.match(p.name))]
    return root / f"v{(max(used) + 1) if used else 1:03d}"


def reserve_render_dir(folder: Path, attempts: int = 50) -> Path:
    """Create the next {folder}/vNNN atomically: two submits never share (and overwrite) a version."""
    for _ in range(attempts):
        target = next_render_dir(folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.mkdir()
        except FileExistsError:
            continue  # taken by another submit meanwhile: next one
        return target
    raise RuntimeError(f"no free render version in {folder}")
