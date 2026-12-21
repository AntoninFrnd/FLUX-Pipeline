"""Public door of houdini_work: the only module other code imports from features.houdini_work.

FLUX Work (ADR 0051, ADR 0090) left for bricks/flux_houdini_work (bricks step 7): versions, lock and templates of a
task folder, the autosave copies, the cleaner of the Houdini backups and the render <-> Production Timeline compare.
This door plugs in what only FLUX knows, read at each call so fixtures that patch it are followed:

* where a task folder lives: the project's tokens (``core.tokens_store``) and the ``flux_naming`` layout;
* the templates shipped with FLUX (``BUNDLED_TEMPLATES``, ``backend/resources/scenes/houdini/work``);
* the pipeline index of a project (``features.system``), so the cleaner's scan need not walk;
* the Production Timeline lookups (``features.production``) of the render sync.
"""

from __future__ import annotations

from pathlib import Path

from core.tokens_store import load_tokens
from flux_houdini_work import Document, Timeline
from flux_houdini_work.core import render_sync
from flux_houdini_work.infrastructure import autosave, work_store
from flux_houdini_work.infrastructure.autosave import autosave_dir, autosave_root, next_slot_path
from flux_houdini_work.infrastructure.autosave import interval_minutes as autosave_interval_minutes
from flux_houdini_work.infrastructure.work_store import (
    TASK_CATEGORY,
    WorkError,
    abort_version,
    commit_version,
    hip_ext_for_license,
    identify,
    latest_ok,
    list_versions,
    read_lock,
    release_lock,
    reserve_version,
    take_lock,
    task_status,
)
from flux_houdini_work.services import backup_cleaner
from flux_houdini_work.services.backup_cleaner import keep_days as backup_keep_days
from flux_naming import layout
from flux_naming.naming import validate_token
from flux_naming.tokens import ep_of_seq

from features.production import api as production_api
from features.system import api as system_api

# Templates (w000 source) shipped with FLUX: <step>.hip, else default_sop / default_lop.hip by the step's network
# (built by dcc/houdini/work_template_build.py).
BUNDLED_TEMPLATES = Path(__file__).resolve().parents[2] / "resources" / "scenes" / "houdini" / "work"

__all__ = [
    "BUNDLED_TEMPLATES",
    "TASK_CATEGORY",
    "WorkError",
    "abort_version",
    "autosave_candidate",
    "autosave_dir",
    "autosave_interval_minutes",
    "autosave_root",
    "backup_keep_days",
    "commit_version",
    "delete_backups",
    "hip_ext_for_license",
    "identify",
    "latest_ok",
    "list_versions",
    "next_slot_path",
    "production_ranges",
    "read_lock",
    "recover_autosave",
    "release_lock",
    "render_apply",
    "render_plan",
    "reserve_version",
    "scan_backups",
    "start_work",
    "take_lock",
    "task_status",
    "template_hip",
    "work_dir",
]


def work_dir(project_path: str | Path, seq: str, shot: str, task: str) -> Path:
    """Folder of a work task (*task* = a shot step: fx, cfx, light, render). *shot* empty = a sequence task.

    ADR 0097 (2026-11-30): shots/[ep/]seq/[shot/]work/houdini/<step>. The step must be one of the project's
    step_shot tokens (matched as is, no case folding: D61).
    """
    project = Path(project_path)
    seq = _check_name("Sequence", seq)
    task = _check_name("Tache", task)
    shot = _check_name("Shot", shot) if (shot or "").strip() else ""

    tokens = load_tokens(project) or {}
    if task not in (tokens.get("step_shot") or []):
        raise WorkError(f"Etape de plan inconnue : {task}")
    ep = ep_of_seq(tokens, seq)
    base = layout.shot_root(project, seq, shot, ep) if shot else layout.seq_root(project, seq, ep)
    return base.joinpath(*work_store.WORK_SUBDIR, task)


def template_hip(project_path: str | Path, task: str) -> tuple[Path | None, str]:
    """(template scene of *task*, "project" | "flux"), (None, "") when there is none."""
    return work_store.template_hip(project_path, task, BUNDLED_TEMPLATES)


def start_work(
    folder: str | Path,
    project_path: str | Path,
    *,
    project: str,
    seq: str,
    shot: str,
    task: str,
    author: str = "",
    host: str = "",
) -> Document:
    """What to open for a task: its newest committed scene, the template copied into w000 when it has none."""
    return work_store.start_work(
        folder,
        project_path,
        BUNDLED_TEMPLATES,
        project=project,
        seq=seq,
        shot=shot,
        task=task,
        author=author,
        host=host,
    )


def autosave_candidate(folder: str | Path, project: str, seq: str, shot: str, task: str) -> Document | None:
    """Autosave of this machine newer than the newest version of the work, to propose at opening."""
    return autosave.candidate(autosave.autosave_root(), folder, project, seq, shot, task)


def recover_autosave(
    folder: str | Path,
    *,
    project: str,
    seq: str,
    shot: str,
    task: str,
    author: str = "",
    host: str = "",
) -> Document:
    """The newest autosave of the work becomes the next version wNNN+1 (never an overwrite)."""
    return autosave.recover(
        autosave.autosave_root(), folder, project=project, seq=seq, shot=shot, task=task, author=author, host=host
    )


def scan_backups(
    project_path: str | Path,
    project_name: str,
    *,
    days: int | None = None,
    now: float | None = None,
    root: str | Path | None = None,
) -> Document:
    """The old Houdini backups and autosaves the cleaner would delete; task folders from the pipeline index."""
    return backup_cleaner.scan(project_path, project_name, days=days, now=now, root=root, indexed_dirs=_indexed_dirs)


def delete_backups(
    project_path: str | Path,
    project_name: str,
    ids: list[str],
    *,
    days: int | None = None,
    now: float | None = None,
    root: str | Path | None = None,
) -> Document:
    """Delete the validated ids that a fresh walk still lists (final); a journal is written."""
    return backup_cleaner.apply(project_path, project_name, ids, days=days, now=now, root=root)


def production_ranges(production: Document, seq: str) -> dict[str, tuple[int, int] | None]:
    """{shot: (start, end) | None} of the sequence's shots in Production, Timeline order."""
    return render_sync.production_ranges(_timeline(), production, seq)


def render_plan(
    blocks: list[Document], base_blocks: list[Document] | None, production: Document, seq: str
) -> dict[str, list[Document]]:
    """Three-way compare scene / base version / Production of the render Work."""
    return render_sync.plan(_timeline(), blocks, base_blocks, production, seq)


def render_apply(production: Document, seq: str, push: list[Document], create: list[Document]) -> dict[str, list[str]]:
    """Write the pushed ranges and created shots into *production* (in place); locked shots are kept."""
    return render_sync.apply(_timeline(), production, seq, push, create)


def _check_name(kind: str, value: str) -> str:
    value = (value or "").strip()
    if validate_token(value):
        raise WorkError(f"{kind} invalide : {value!r}")
    return value


def _indexed_dirs(project: Path) -> list[str] | None:
    """The folders of the project's pipeline index, None when it has none usable."""
    index = system_api.load_pipeline_index(project)
    return None if index is None else list(index["dirs"])


def _timeline() -> Timeline:
    """The Production lookups, from the module as it is at call time (tests patch it)."""
    return production_api
