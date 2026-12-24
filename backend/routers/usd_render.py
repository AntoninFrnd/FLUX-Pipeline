"""/usd-render: how the shots are rendered, decided by the project, then the sequence, then the shot.

GET    /usd-render/{project}?sequence=&shot=          the level asked for: the shot, the sequence, else the project
POST   /usd-render/{project}?sequence=&shot=          {"key", "value", "reason"}
DELETE /usd-render/{project}?sequence=&shot=&key=     the levels before decide again
    -> {"settings", "aovs", "changes": {"project", "sequence", "shot"}, "standardAovs", "engines", "cameras"}
A key is a setting (`samples`) or an AOV (`aov/albedo`): false to turn it off, true to take it back, or its description.
400 for a value that makes no sense, 403 without the right, 409 when a file cannot be read or written.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from core import config
from fastapi import APIRouter, HTTPException
from features.roles import api as roles
from features.usd import shot_render
from features.usd._shot_lines import find_shot_file
from features.usd.reassembly import not_followed
from flux_usd import AOVS, ENGINES, BuildReport, UsdFileError, find_cameras
from pydantic import BaseModel
from utils.project_utils import get_project_path, project_exists

router = APIRouter()


class ChoiceRequest(BaseModel):
    key: str
    value: Any
    reason: str = ""


@router.get("/{project}")
def read_settings(project: str, sequence: str = "", shot: str = "") -> dict[str, Any]:
    return _answer(_find_project(project), sequence, shot)


@router.post("/{project}")
def choose_value(project: str, request: ChoiceRequest, sequence: str = "", shot: str = "") -> dict[str, Any]:
    folder = _find_project(project)
    by = config.get_current_user() or ""

    def choose() -> BuildReport:
        return shot_render.choose_render_value(
            folder, request.key, request.value, by=by, reason=request.reason.strip(), sequence=sequence, shot=shot
        )

    _change(project, shot, choose)
    return _answer(folder, sequence, shot)


@router.delete("/{project}")
def release_value(project: str, key: str, sequence: str = "", shot: str = "") -> dict[str, Any]:
    folder = _find_project(project)
    _change(project, shot, lambda: shot_render.release_render_value(folder, key, sequence=sequence, shot=shot))
    return _answer(folder, sequence, shot)


def _find_project(project: str) -> Path:
    if not project_exists(project):
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project}")
    return get_project_path(project)


def _change(project: str, shot: str, change: Callable[[], BuildReport]) -> None:
    # A shot is changed by who may change its casting, the levels above it by who sets the project.
    right = "edit_entity" if shot else "project_settings"
    if not roles.may_act(project) or not roles.can(project, right):
        raise HTTPException(status_code=403, detail=f"Ton rôle dans {project} ne permet pas de changer ce rendu")
    try:
        report = change()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except UsdFileError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not report.files:
        raise HTTPException(status_code=409, detail=" ; ".join(not_followed(report, "")))


def _answer(project: Path, sequence: str, shot: str) -> dict[str, Any]:
    try:
        state = shot_render.render_state(project, sequence, shot)
        cameras = find_cameras(find_shot_file(project, sequence, shot)) if shot else []
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UsdFileError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    answer = asdict(state)
    return {
        **answer.pop("choices"),
        "changes": answer,
        "standardAovs": list(AOVS),
        "engines": list(ENGINES),
        "cameras": cameras,
    }
