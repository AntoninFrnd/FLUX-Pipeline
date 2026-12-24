"""Freeze LIVE -> vNNN before a farm submission (ADR 0009 / 0017), and the render version folders.

The farm must only read immutable vNNN files: a LIVE pointer can move while a job renders, and the frames would then
mix two versions.

  * Shot: regenerate the shot stage frozen (vNNN paths instead of LIVE for every department layer and asset).
  * Any USD: a LIVE pointer picked by the user is replaced by its vNNN.

Then the whole dependency closure is audited: LIVE pointers still reachable deeper (a department vNNN that references
an asset LIVE) and unresolved paths are reported as warnings, never blocking.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from flux_runtime.json_files import JsonEntry
from flux_runtime.logs import get_logger

from flux_render.core.ports import LiveTarget, ShotStages
from flux_render.infrastructure.usd_audit import Audit, audit_dependencies

log = get_logger(__name__)

# The pipe's LIVE folder and suffix: live/<base>_live<ext>, or <base>_live_<element><ext> for one element of a task.
LIVE_LABEL = "live"
RENDER_STEP = "render"
FREEZE_AT_START_SCRIPT = Path(__file__).resolve().parents[1] / "farm_scripts" / "flux_freeze_at_start.py"
_VERSION_DIR = re.compile(r"^v(\d{3,})$")


def is_live_pointer(path: Path) -> bool:
    """live/<base>_live<ext> or its element form: the folder and the suffix, never the folder alone."""
    path = Path(path)
    suffix = f"_{LIVE_LABEL}"
    return path.parent.name == LIVE_LABEL and (path.stem.endswith(suffix) or f"{suffix}_" in path.stem)


def resolve_live(path: Path, live_target: LiveTarget) -> Path:
    """The vNNN a LIVE pointer targets (the file itself when it is not a pointer or its target is missing)."""
    path = Path(path)
    if not is_live_pointer(path):
        return path
    target = live_target(path)
    if target and (path.parent / target).is_file():
        return path.parent / target
    return path


def _warnings(audit: Audit) -> list[str]:
    out = [f"LIVE encore lu par le rendu (non fige) : {p}" for p in audit["live_pointers"]]
    return out + [f"Fichier introuvable : {p}" for p in audit["unresolved"]]


def _audited(usd: Path, info: JsonEntry, earlier: list[str] | None = None) -> JsonEntry:
    audit = audit_dependencies(usd, is_live_pointer)
    return {"usd": str(usd), **info, "audit": audit, "warnings": [*(earlier or []), *_warnings(audit)]}


def freeze_usd(usd_path: Path, live_target: LiveTarget, *, freeze: bool = True) -> JsonEntry:
    """Pick the vNNN behind a LIVE pointer, then audit what the job will read."""
    usd_path = Path(usd_path)
    frozen = resolve_live(usd_path, live_target) if freeze else usd_path
    if freeze and frozen == usd_path and is_live_pointer(usd_path):
        log.warning("LIVE pointer without a readable target: %s", usd_path)
    return _audited(frozen, {"frozen": not is_live_pointer(frozen)})


def freeze_shot(
    stages: ShotStages, project_path: Path, seq: str, shot: str, *, user: str = "", freeze: bool = True
) -> JsonEntry:
    """Shot stage to render: a frozen stage version (default) or the current LIVE."""
    if not freeze:
        live = stages.shot_live_file(project_path, seq, shot)
        if not live.is_file():
            raise FileNotFoundError(f"Pas de stage pour le shot {seq}/{shot}")
        return _audited(live, {"version": None, "frozen": False})
    entry, result = _new_stage(stages, project_path, seq, shot, user, frozen=True)
    return _audited(entry, {"version": result.get("version"), "frozen": True}, list(result.get("warnings") or []))


def live_shot(stages: ShotStages, project_path: Path, seq: str, shot: str, *, user: str = "") -> JsonEntry:
    """Shot stage still reading LIVE, regenerated now (casting and departments as at the click).

    For a scheduled job frozen when it starts: the blade replaces its LIVE paths then
    (farm_scripts/flux_freeze_at_start.py). A version, not the shot LIVE: that pointer may target a
    frozen stage written by an earlier submit.
    """
    entry, result = _new_stage(stages, project_path, seq, shot, user, frozen=False)
    return {"usd": str(entry), "version": result.get("version"), "frozen": False, "audit": {},
            "warnings": list(result.get("warnings") or [])}  # fmt: skip


def _new_stage(
    stages: ShotStages, project_path: Path, seq: str, shot: str, user: str, *, frozen: bool
) -> tuple[Path, JsonEntry]:
    result = stages.write_stage(project_path, seq, shot, user=user, frozen=frozen)
    entry = result.get("entry")
    if entry is None:
        raise FileNotFoundError(f"Pas de stage pour le shot {seq}/{shot}")
    return Path(entry), result


def copy_freeze_script(job_dir: Path) -> Path:
    """Copy the blade freeze script into the job folder: the job never depends on this FLUX install."""
    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    target = job_dir / FREEZE_AT_START_SCRIPT.name
    shutil.copyfile(FREEZE_AT_START_SCRIPT, target)
    return target


def publish_folder(usd_path: Path) -> Path:
    """Publish folder of a published USD: the parent of its live/ or vNNN/ folder, else its own folder."""
    parent = Path(usd_path).parent
    if parent.name == LIVE_LABEL or _VERSION_DIR.match(parent.name):
        return parent.parent
    return parent


def usd_render_folder(usd_path: Path) -> Path:
    """{publish folder}/render: the folder of the render vNNN/ of a USD picked by path."""
    return publish_folder(usd_path) / RENDER_STEP


def next_render_dir(folder: Path) -> Path:
    """{folder}/vNNN, next free version (flat folder, no per-format subfolder)."""
    root = Path(folder)
    used: list[int] = []
    for child in root.glob("v*"):
        if not child.is_dir():
            continue

        match = _VERSION_DIR.match(child.name)
        if match:
            used.append(int(match.group(1)))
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
