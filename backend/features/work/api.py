"""Public door of FLUX Work: the only module other code imports from features.work.

FLUX Work (ADR 0051, ADR 0090) left for bricks/flux_work (bricks step 7): versions, lock and templates of a
task folder, the autosave copies and the cleaner of the Houdini backups.
This door plugs in what only FLUX knows, read at each call so fixtures that patch it are followed:

* where a task folder lives: the project's tokens (``core.tokens_store``) and the ``flux_naming`` layout;
* the templates shipped with FLUX (``BUNDLED_TEMPLATES``, ``backend/resources/scenes/houdini/work``);
* the pipeline index of a project (``features.system``), so the cleaner's scan need not walk.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from core.tokens_store import load_tokens
from flux_folders import fps_of
from flux_naming import layout
from flux_naming.constants import RESERVED_DIRS
from flux_naming.naming import FileTokens, validate_token
from flux_naming.tokens import ep_of_seq
from flux_work import SOFTWARE_EXTS, Document, SceneSetup, WorkRef, software_of
from flux_work.infrastructure import autosave, work_store
from flux_work.infrastructure.autosave import autosave_dir, autosave_root, next_slot_path
from flux_work.infrastructure.autosave import interval_minutes as autosave_interval_minutes
from flux_work.infrastructure.work_store import (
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
from flux_work.services import backup_cleaner
from flux_work.services.add_scene import add_scene
from flux_work.services.backup_cleaner import apply as delete_backups
from flux_work.services.backup_cleaner import keep_days as backup_keep_days
from flux_work.services.open_scene import resume_scene, start_scene
from flux_work.services.save_open_scene import save_open_scene

from features.folder_manager import api as folders
from features.production import api as production
from features.system import api as system_api
from features.work.launch_session import LaunchSession

# Templates (w000 source) shipped with FLUX: <step>.hip, else default_sop / default_lop.hip by the step's network
# (built by dcc/houdini/work_template_build.py).
# The step that tries a look: its first scene shows the assembled USD, and nothing it holds is ever published.
LOOKDEV_STEP = "lookdev"

BUNDLED_TEMPLATES = Path(__file__).resolve().parents[2] / "resources" / "scenes" / "houdini" / "work"

__all__ = [
    "BUNDLED_TEMPLATES",
    "TASK_CATEGORY",
    "LaunchSession",
    "WorkError",
    "WorkRef",
    "abort_version",
    "add_scene",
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
    "read_lock",
    "recover_autosave",
    "release_lock",
    "reserve_version",
    "resume_scene",
    "save_open_scene",
    "scan_backups",
    "scene_setup",
    "software_of",
    "start_scene",
    "start_work",
    "take_lock",
    "task_status",
    "template_hip",
    "work_dir",
    "work_versions",
]


def work_dir(project_path: str | Path, ref: WorkRef) -> Path:
    """Folder of a work: {asset, shot or sequence folder}/work/<software>/<step>.

    The step only needs a valid name: one made by hand is worth as much as a step of the project's list.
    """
    project = Path(project_path)
    task = _check_name("Etape", ref.task)
    if task in RESERVED_DIRS:
        raise WorkError(f"Etape reservee : {task!r}")
    if ref.software not in SOFTWARE_EXTS:
        raise WorkError(f"Logiciel de travail inconnu : {ref.software!r}")

    if ref.name:
        entity = layout.asset_root(project, _check_name("Type", ref.type), _check_name("Asset", ref.name))
    else:
        seq = _check_name("Sequence", ref.seq)
        entity = layout.seq_root(project, seq, ep_of_seq(load_tokens(project) or {}, seq))
        if ref.shot:
            entity = entity / _check_name("Shot", ref.shot)
    return entity / work_store.WORK_DIR / ref.software / task


def work_versions(project_path: str | Path, ref: WorkRef) -> list[Document]:
    """The saved scenes of a step in every software, newest first; templates and failed saves are left out."""
    found: list[Document] = []
    for software in SOFTWARE_EXTS:
        folder = work_dir(project_path, replace(ref, software=software))
        for version in list_versions(folder):
            if version.get("state") == "ok" and version.get("scene") and version["version"] != "w000":
                found.append({**version, "software": software})
    found.sort(key=_saved_at, reverse=True)
    return found


def template_hip(project_path: str | Path, task: str) -> tuple[Path | None, str]:
    """(template scene of *task*, "project" | "flux"), (None, "") when there is none."""
    return work_store.template_hip(project_path, task, BUNDLED_TEMPLATES)


def scene_setup(project_path: str | Path, ref: WorkRef) -> SceneSetup:
    """How the first scene of a task starts: the frame rate of the project, the range of the shot in the planning,
    and for Houdini the template of the step. A look test without a template of the project starts on the USD."""
    project = Path(project_path)
    template: Path | None = None
    subject: Path | None = None
    if ref.software == "houdini":
        template, origin = template_hip(project, ref.task)
        if ref.task == LOOKDEV_STEP and origin != "project":
            template, subject = None, _assembled_usd(project, ref)
    return SceneSetup(
        fps=fps_of(folders.read_project_config(project)),
        frames=_shot_frames(project.name, ref) if ref.shot else None,
        template=template.as_posix() if template else "",
        subject=subject.as_posix() if subject else "",
    )


def start_work(
    folder: str | Path, project_path: str | Path, ref: WorkRef, *, author: str = "", host: str = ""
) -> Document:
    """What to open for a task: its newest committed scene, the template copied into w000 when it has none."""
    return work_store.start_work(folder, project_path, BUNDLED_TEMPLATES, ref, author=author, host=host)


def autosave_candidate(folder: str | Path, ref: WorkRef) -> Document | None:
    """Autosave of this machine newer than the newest version of the work, to propose at opening."""
    return autosave.candidate(autosave.autosave_root(), folder, ref)


def recover_autosave(folder: str | Path, ref: WorkRef, *, author: str = "", host: str = "") -> Document:
    """The newest autosave of the work becomes the next version wNNN+1 (never an overwrite)."""
    return autosave.recover(autosave.autosave_root(), folder, ref, author=author, host=host)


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


def _assembled_usd(project: Path, ref: WorkRef) -> Path:
    """The USD of the asset or the shot. Raises WorkError when there is nothing to look at yet."""
    tokens: FileTokens = {"type": ref.type, "name": ref.name}
    if ref.shot:
        tokens = {"seq": ref.seq, "shot": ref.shot, "ep": ep_of_seq(load_tokens(project) or {}, ref.seq) or ""}

    file = layout.usd_entry_file(project, tokens) if ref.name or ref.shot else None
    if file is None or not file.is_file():
        raise WorkError(f"{ref.name or ref.shot or ref.seq} n'a pas encore d'USD : publie d'abord son modele")
    return file


def _shot_frames(project: str, ref: WorkRef) -> tuple[int, int] | None:
    planning = production.load_production(project)
    sequence = production.find_sequence(planning, ref.seq)
    shot = production.find_shot(planning, sequence["id"], ref.shot) if sequence else None
    if not shot or shot.get("frame_start") is None or shot.get("frame_end") is None:
        return None
    return int(shot["frame_start"]), int(shot["frame_end"])


def _saved_at(version: Document) -> tuple[str, str]:
    """Date then version: the date has no fraction of a second, two quick saves share it."""
    return str(version.get("date") or ""), str(version["version"])


def _check_name(kind: str, value: str) -> str:
    value = (value or "").strip()
    if validate_token(value):
        raise WorkError(f"{kind} invalide : {value!r}")
    return value


def _indexed_dirs(project: Path) -> list[str] | None:
    """The folders of the project's pipeline index, None when it has none usable."""
    index = system_api.load_pipeline_index(project)
    return None if index is None else list(index["dirs"])
