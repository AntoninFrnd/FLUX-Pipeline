"""Save the scene open in Maya or Houdini as the next version of a work (ADR 0103).

The artist asks from FLUX, not from the software: what could surprise them (the lock of someone else, a scene that
comes from somewhere else, a newer version) is returned as questions, and nothing is written before they confirm.
"""

from __future__ import annotations

from pathlib import Path

from flux_runtime.logs import get_logger

from flux_work.core.ports import Document, SceneState, Session, SessionError
from flux_work.core.work_ref import WorkRef
from flux_work.infrastructure import work_store

log = get_logger(__name__)


def save_open_scene(
    folder: Path, ref: WorkRef, session: Session, *, author: str, host: str, comment: str = "", confirmed: bool = False
) -> Document:
    """{"saved": True, version, scene...}, or {"saved": False, "questions"} when the artist must confirm first."""
    try:
        state = session.state()
    except SessionError as exc:
        raise work_store.WorkError(str(exc)) from exc

    status = work_store.task_status(folder, author=author, host=host)
    questions = lock_question(folder, author=author, host=host) + _questions(folder, status, state)
    if questions and not confirmed:
        return {"saved": False, "questions": questions}

    reserved = work_store.reserve_version(
        folder,
        ref,
        author=author,
        host=host,
        based_on=_loaded_version(folder, state),
        comment=comment,
        software_version=state.software_version,
        license=state.license,
        ext=state.ext,
    )
    version = str(reserved["version"])
    try:
        session.save_as(str(reserved["scene"]), ref, version)
        saved = work_store.commit_version(folder, version)
    except (SessionError, work_store.WorkError) as exc:
        work_store.abort_version(folder, version)
        raise work_store.WorkError(f"{version} non sauvee : {exc}") from exc

    # Once the scene is on disk: a failed save must not leave the task locked.
    work_store.take_lock(folder, author=author, host=host, force=True)
    log.info("Work saved from FLUX: %s by %s", saved["scene"], author)
    return {"saved": True, **saved}


def lock_question(folder: Path, *, author: str, host: str) -> list[Document]:
    """The question to ask when someone else works on this task, none otherwise."""
    lock = work_store.read_lock(folder)
    if not lock or not work_store.task_status(folder, author=author, host=host)["read_only"]:
        return []
    return [{"kind": "locked", "author": lock.get("author"), "since": lock.get("since")}]


def _questions(folder: Path, status: Document, state: SceneState) -> list[Document]:
    questions: list[Document] = []
    loaded = _loaded_version(folder, state)
    latest = status["latest"]
    comes_from_a_work = work_store.identify(state.path) is not None
    # A scene without a name is new, often with the last version imported in it: saving it surprises nobody.
    if state.path and not loaded and (latest or comes_from_a_work):
        questions.append({"kind": "other_scene", "scene": Path(state.path).name, "latest": latest})
    elif loaded and latest and loaded != latest:
        questions.append({"kind": "newer_version", "loaded": loaded, "latest": latest})
    return questions


def _loaded_version(folder: Path, state: SceneState) -> str:
    """The version of this work the open scene is, empty for any other scene."""
    scene = Path(state.path)
    if not state.path or work_store.identify(scene) is None or scene.parent.resolve() != folder.resolve():
        return ""
    return scene.stem
