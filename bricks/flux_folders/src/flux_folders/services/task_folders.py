"""Task folders made by hand, from Production or the Folder Manager (ADR 0103).

  {entity}/{step}/{task}[/{variant}]      publishable like any other task
  {entity}/work/<maya|houdini>/{step}     the work scenes of a step

The step and the task are free names: cleaned, refused when FLUX keeps that name for itself. A step never comes
without its task, Production ignoring an empty step folder.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from flux_naming import layout
from flux_naming.constants import RESERVED_DIRS, RESERVED_TASK_DIRS, WORK_DIR
from flux_naming.naming import format_token, is_version_label, validate_token
from flux_naming.tokens import ep_of_seq
from flux_runtime.logs import get_logger

from flux_folders.core.ports import TokenStore

log = get_logger(__name__)

WORK_SOFTWARES = ("maya", "houdini")
_WORK_VERSION = re.compile(r"w\d+", re.IGNORECASE)


@dataclass(frozen=True)
class TaskFolderRequest:
    """What the artist asks: an asset (type, name) or a shot (seq, shot), a step, then a task or a software."""

    step: str
    task: str = ""
    variant: str = ""
    software: str = ""  # set = the work folder of the step, task and variant unused
    type: str = ""
    name: str = ""
    seq: str = ""
    shot: str = ""


@dataclass(frozen=True)
class TaskFolder:
    """The folder a request gives, before or after its creation."""

    path: Path
    step: str
    exists: bool


class TaskFolders:
    """The task folders of a project, through its tokens."""

    def __init__(self, tokens: TokenStore) -> None:
        self._tokens = tokens

    def find(self, project_path: Path, request: TaskFolderRequest) -> TaskFolder:
        """Where *request* goes, nothing created. ValueError with the reason when a name is refused."""
        entity = self._entity_root(project_path, request)
        if not entity.is_dir():
            raise ValueError(f"Pas de dossier sur le disque pour {entity.name}")

        step = _name("Step", request.step, RESERVED_DIRS)
        if request.software:
            if request.software not in WORK_SOFTWARES:
                raise ValueError(f"Logiciel inconnu : {request.software}")
            path = _existing_spelling(entity / WORK_DIR / request.software, step)
            return TaskFolder(path, path.name, path.is_dir())

        step_folder = _existing_spelling(entity, step)
        path = _existing_spelling(step_folder, _name("Tâche", request.task, RESERVED_TASK_DIRS))
        if request.variant.strip():
            path = _existing_spelling(path, _name("Variante", request.variant, RESERVED_TASK_DIRS))
        return TaskFolder(path, step_folder.name, path.is_dir())

    def create(self, project_path: Path, request: TaskFolderRequest) -> TaskFolder:
        """Create the folder and make its step known to the project. FileExistsError when it is already there."""
        folder = self.find(project_path, request)
        if folder.exists:
            raise FileExistsError(f"Ce dossier existe déjà : {layout.rel_posix(project_path, folder.path)}")
        folder.path.mkdir(parents=True)
        section = "step_shot" if request.shot else "step"
        self._tokens.add(project_path, section, folder.step)
        log.info("Task folder created by hand: %s", folder.path)
        return TaskFolder(folder.path, folder.step, exists=True)

    def _entity_root(self, project_path: Path, request: TaskFolderRequest) -> Path:
        if request.shot:
            seq, shot = _entity_name("Séquence", request.seq), _entity_name("Shot", request.shot)
            return layout.shot_root(project_path, seq, shot, ep_of_seq(self._tokens.load(project_path), seq))
        return layout.asset_root(project_path, _entity_name("Type", request.type), _entity_name("Asset", request.name))


def _name(label: str, raw: str, reserved: frozenset[str]) -> str:
    """The free name *raw* as a folder name, or ValueError."""
    name = format_token(raw)
    if not name or validate_token(name) is not None:
        raise ValueError(f"{label} : donne un nom avec des lettres et des chiffres")
    if is_reserved_name(name, reserved):
        raise ValueError(f"{label} : le nom {name} est réservé par FLUX")
    return name


def is_reserved_name(name: str, reserved: frozenset[str]) -> bool:
    """True for a name FLUX keeps for itself: *reserved*, a published version or a work version."""
    lowered = name.lower()
    return lowered in reserved or is_version_label(lowered) or _WORK_VERSION.fullmatch(name) is not None


def _entity_name(label: str, value: str) -> str:
    if validate_token(value) is not None:
        raise ValueError(f"{label} invalide : {value!r}")
    return value


def _existing_spelling(parent: Path, name: str) -> Path:
    """parent/name, spelled like the folder already there: fxfire and fxFire are one folder on Windows, not on Linux."""
    if parent.is_dir():
        for child in parent.iterdir():
            if child.name.lower() == name.lower():
                return child
    return parent / name
