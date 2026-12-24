"""Open a work scene in Maya or Houdini from FLUX: go on from a saved version, or start a task on a ready scene.

A saved version is never opened itself: its copy, named as the next version, is. Whatever is open and not saved in the
software would be lost, so it is returned as a question, and nothing is written before the artist confirms.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_work.core.ports import Document, SceneSetup, SceneState, Session, SessionError
from flux_work.core.work_ref import WorkRef
from flux_work.infrastructure import work_store
from flux_work.services.save_open_scene import lock_question

log = get_logger(__name__)


def resume_scene(
    folder: Path, ref: WorkRef, session: Session, *, version: str, author: str, host: str, confirmed: bool = False
) -> Document:
    """{"opened": True, version, scene, based_on}, or {"opened": False, "questions"} when the artist must confirm."""
    source = _saved_version(folder, version)
    state = _state_of(session)
    scene = Path(str(source["scene"]))
    if state.path and Path(state.path).resolve() == scene.resolve():
        raise work_store.WorkError(f"{version} est deja ouverte")
    if _is_newer(str(source.get("software_version") or ""), state.software_version):
        raise work_store.WorkError(f"{version} vient d'une version plus recente du logiciel : ouvre celle-ci d'abord")
    questions = _questions(folder, state, author, host)
    if questions and not confirmed:
        return {"opened": False, "questions": questions}

    reserved = work_store.reserve_version(
        folder,
        ref,
        author=author,
        host=host,
        based_on=version,
        software_version=str(source.get("software_version") or ""),
        license=str(source.get("license") or ""),
        category=str(source.get("category") or ""),
        ext=scene.suffix,
    )
    copy = str(reserved["version"])
    try:
        shutil.copyfile(scene, str(reserved["scene"]))
        work_store.commit_version(folder, copy)
    except (OSError, work_store.WorkError) as exc:
        work_store.abort_version(folder, copy)
        raise work_store.WorkError(f"Copie de {version} impossible : {exc}") from exc

    try:
        session.open(str(reserved["scene"]))
    except SessionError as exc:
        raise work_store.WorkError(f"{copy} est copiee mais ne s'ouvre pas : {exc}") from exc

    work_store.take_lock(folder, author=author, host=host, force=True)
    log.info("Work resumed from FLUX: %s from %s by %s", reserved["scene"], version, author)
    return {"opened": True, "version": copy, "scene": reserved["scene"], "based_on": version}


def start_scene(
    folder: Path,
    ref: WorkRef,
    session: Session,
    setup: SceneSetup,
    *,
    author: str,
    host: str,
    confirmed: bool = False,
) -> Document:
    """First version of a task, on a new scene. Same answers as resume_scene."""
    if work_store.latest_ok(folder) is not None:
        raise work_store.WorkError("La tache a deja une scene : reprends-la")
    state = _state_of(session)
    questions = _questions(folder, state, author, host)
    if questions and not confirmed:
        return {"opened": False, "questions": questions}

    try:
        session.new(setup)
        state = session.state()
    except SessionError as exc:
        raise work_store.WorkError(f"Scene neuve impossible : {exc}") from exc

    reserved = work_store.reserve_version(
        folder,
        ref,
        author=author,
        host=host,
        software_version=state.software_version,
        license=state.license,
        ext=state.ext,
    )
    version = str(reserved["version"])
    try:
        session.save_as(str(reserved["scene"]), ref, version)
        work_store.commit_version(folder, version)
    except (SessionError, work_store.WorkError) as exc:
        work_store.abort_version(folder, version)
        raise work_store.WorkError(f"{version} non sauvee : {exc}") from exc

    work_store.take_lock(folder, author=author, host=host, force=True)
    log.info("Task started from FLUX: %s by %s", reserved["scene"], author)
    return {"opened": True, "version": version, "scene": reserved["scene"], "based_on": ""}


def _saved_version(folder: Path, version: str) -> Document:
    for saved in work_store.list_versions(folder):
        if saved["version"] == version and saved.get("state") == work_store.STATE_OK and saved.get("scene"):
            return saved
    raise work_store.WorkError(f"Version introuvable : {version}")


def _state_of(session: Session) -> SceneState:
    try:
        return session.state()
    except SessionError as exc:
        raise work_store.WorkError(str(exc)) from exc


def _questions(folder: Path, state: SceneState, author: str, host: str) -> list[Document]:
    questions = lock_question(folder, author=author, host=host)
    if state.modified:
        questions.append({"kind": "unsaved", "scene": Path(state.path).name})
    return questions


def _is_newer(saved_with: str, running: str) -> bool:
    """Whether the scene comes from a newer software; an unknown version is not."""
    return bool(running) and _numbers(saved_with) > _numbers(running)


def _numbers(version: str) -> list[int]:
    return [int(number) for number in re.findall(r"\d+", version)]
