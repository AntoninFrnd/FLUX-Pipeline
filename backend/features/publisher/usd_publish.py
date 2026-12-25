"""Publish USD: a department of an asset, or the motion of one element of a shot.

Export, clean and check, store, then assemble the asset or the shot.

The check comes before the store: a file that would break them is never published, and a doubtful one needs a
reason, which stays in the note of the version.
"""

from __future__ import annotations

import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.publish_store.live_pointer import TMP_PREFIX
from flux_naming.naming import FileTokens, parse_filename
from flux_publisher import Publisher, PublishError, PublishJournal, PublishStore

from features.usd import api as usd_api

if TYPE_CHECKING:
    from flux_usd import Finding

# The step where each department publishes.
_STEPS = {"model": "geo", "look": "shading", "rig": "rig", "groom": "groom"}
_SHOT_STEPS = {"anim": "anim", "cfx": "cfx"}


def steps_of_departments() -> dict[str, str]:
    """The step where each department of an asset publishes."""
    return dict(_STEPS)


@dataclass(frozen=True)
class UsdPublishRequest:
    """What the artist publishes, and why."""

    project_path: Path
    project_name: str
    filename: str
    """The publish name, without version nor extension."""
    department: str
    user: str
    description: str = ""
    override_reason: str = ""
    """Why the warnings of the check are accepted."""
    software: str = ""
    element: str = ""
    """In a shot, the copy of the breakdown that is published: `hero01`."""


@dataclass(frozen=True)
class SceneExport:
    """What the software answered, beside the file it wrote."""

    warnings: list[str]
    loaded: list[str]
    """The USD files that the scene had loaded: they tell what the department was made on."""


@dataclass(frozen=True)
class AssetUpdate:
    """What the assembled asset or shot became after the publish."""

    files: list[str]
    waiting: list[str]
    findings: list[Finding]


@dataclass(frozen=True)
class UsdPublished:
    file: Path
    version: str
    problem: str
    """Why the live version did not follow, empty when it did."""
    warnings: list[str]
    findings: list[Finding]
    asset: AssetUpdate | None
    """None when the asset or the shot was not assembled: the last warning says why."""


@dataclass(frozen=True)
class _Target:
    """What a publish is about."""

    slots: FileTokens
    prim: str
    """The asset name, or the path of the element in the shot."""

    @property
    def is_shot(self) -> bool:
        return bool(self.slots.get("is_shot"))


class UsdPublishRefusedError(Exception):
    """The check found problems, nothing was published."""

    def __init__(self, findings: list[Finding], needs_reason: bool) -> None:
        super().__init__("; ".join(finding.message for finding in findings))
        self.findings = findings
        self.needs_reason = needs_reason


def publish_usd_department(
    request: UsdPublishRequest, export: Callable[[Path], SceneExport], store: PublishStore, journal: PublishJournal
) -> UsdPublished:
    """Publish what *export* writes in the file it is given.

    Raises ValueError when the request does not name a department of a known asset or an element of a shot,
    UsdPublishRefusedError when the check refuses, PublishError when a file cannot be read or written, and what
    *export* raises.
    """
    target = _find_target(request)
    folder = store.resolve_folder(request.project_path, f"{request.filename}.usd")
    if folder is None:
        raise ValueError(f"Dossier de publish introuvable pour {request.filename}")

    # Beside the version folders, at their depth: the relative paths of the textures are already right.
    staging = folder / f"{TMP_PREFIX}{uuid.uuid4().hex}"
    try:
        staging.mkdir(parents=True)
        exported = staging / "export.usd"
        scene = export(exported)
        prepared = staging / f"{request.filename}.usd"
        problems = usd_api.prepare_department(request.project_path, request.department, target.prim, exported, prepared)
        published = f"{request.filename}_{request.element}" if request.element else request.filename
        findings = _name_publish(problems, prepared, published)
        _refuse_problems(findings, request.override_reason)

        if not target.is_shot:
            made_on = usd_api.find_made_on(request.project_path, target.prim, request.department, scene.loaded)
            if made_on:
                usd_api.write_made_on(prepared, made_on)
        usd_api.embed_outside_files(request.project_path, prepared, folder, prepared)
        return _store(request, target, prepared, folder, scene, findings, store, journal)
    except usd_api.UsdFileError as exc:
        raise PublishError(str(exc)) from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _find_target(request: UsdPublishRequest) -> _Target:
    slots = parse_filename(request.filename)
    if slots is None:
        raise ValueError(f"Ce nom n'est pas un nom FLUX : {request.filename}")
    steps = _SHOT_STEPS if slots.get("is_shot") else _STEPS
    expected = steps.get(request.department)
    if expected is None:
        raise ValueError(f"Le département {request.department} ne se publie pas ici")
    if expected != slots["step"]:
        raise ValueError(f"Le département {request.department} se publie dans {expected}, pas dans {slots['step']}")
    if slots.get("is_shot"):
        return _Target(slots, _element_prim(request, slots))
    if not usd_api.is_known_asset(request.project_path, slots["name"]):
        raise ValueError(f"Asset inconnu du projet : {slots['name']}")
    return _Target(slots, slots["name"])


def _element_prim(request: UsdPublishRequest, slots: FileTokens) -> str:
    elements = usd_api.find_cast_elements(request.project_path, slots["seq"], slots["shot"])
    for element in elements:
        if element.name == request.element:
            return element.prim
    shot = f"{slots['seq']}/{slots['shot']}"
    known = ", ".join(element.name for element in elements) or "aucun asset assemblé"
    raise ValueError(f"{request.element or 'Aucun élément'} n'est pas dans le casting du plan {shot} ({known})")


def _name_publish(findings: list[Finding], prepared: Path, published: str) -> list[Finding]:
    """The same findings, about the publish instead of its temporary file, which the artist never sees."""
    named: list[Finding] = []
    for finding in findings:
        is_about_file = finding.where == str(prepared)
        named.append(replace(finding, where=published) if is_about_file else finding)
    return named


def _refuse_problems(findings: list[Finding], reason: str) -> None:
    is_blocked = any(finding.level == "blocking" for finding in findings)
    if is_blocked or (findings and not reason.strip()):
        raise UsdPublishRefusedError(findings, needs_reason=not is_blocked)


def _store(
    request: UsdPublishRequest,
    target: _Target,
    prepared: Path,
    folder: Path,
    scene: SceneExport,
    findings: list[Finding],
    store: PublishStore,
    journal: PublishJournal,
) -> UsdPublished:
    versions: list[Path] = []
    hooks: dict[str, Any] = {}

    def after_publish(dest_folder: Path, base: str, extension: str, version_file: Path, user: str) -> object:
        versions.append(version_file)
        hooks.update(usd_api.after_usd_publish(dest_folder, base, extension, version_file, user=user))
        return hooks

    problem = ""
    try:
        Publisher(store, journal, after_publish).copy_publish(
            prepared,
            folder,
            request.filename,
            _note(request, findings),
            request.user,
            request.project_name,
            request.software,
            request.element,
        )
    except (PublishError, OSError) as exc:
        # Without a version nothing is published; with one, only live stayed behind.
        if not versions:
            raise PublishError(str(exc)) from exc
        problem = str(exc)
        if isinstance(exc, OSError):
            problem = f"{versions[0].parent.name} est publiée, mais son fichier live ne se lit pas : {exc}"

    published = versions[0]
    warnings = [*scene.warnings, *_hook_warnings(request, target, hooks, published.parent.name)]
    update = _assembly_update(request, target, hooks)
    return UsdPublished(published, published.parent.name, problem, warnings, findings, update)


def _hook_warnings(request: UsdPublishRequest, target: _Target, hooks: dict[str, Any], version: str) -> list[str]:
    """What did not follow the publish, which stands."""
    warnings: list[str] = []
    if hooks["proxy_problem"]:
        warnings.append(f"Le proxy n'a pas été créé : {hooks['proxy_problem']}")
    if hooks["asset_problem"]:
        assembled = "Le plan" if target.is_shot else "L'asset"
        warnings.append(f"{assembled} n'a pas été assemblé : {hooks['asset_problem']}")
    elif target.is_shot:
        warnings.extend(_shown_instead(request, target.slots, version))
    elif hooks["asset"] is None:
        used = usd_api.base_in_asset(request.project_path, target.prim, target.slots["step"])
        warnings.append(f"Ce publish n'entre pas dans l'asset, qui utilise {used}")
    return warnings


def _shown_instead(request: UsdPublishRequest, slots: FileTokens, version: str) -> list[str]:
    """Say when the shot shows another task, variant or version of the element than the one just published."""
    published = f"{slots['step']}/{slots['task']}/{slots['variant']}/{request.element} {version}"
    shown = usd_api.find_shown_version(
        request.project_path, slots["seq"], slots["shot"], slots["step"], request.element
    )
    if shown == published:
        return []
    return [f"Le plan ne montre pas ce publish. Il montre pour {request.element} : {shown or 'rien'}"]


def _assembly_update(request: UsdPublishRequest, target: _Target, hooks: dict[str, Any]) -> AssetUpdate | None:
    report = hooks["asset"]
    if report is None:
        return None
    waiting: list[str] = []
    if target.is_shot:
        state = usd_api.shot_state(request.project_path, target.slots["seq"], target.slots["shot"])
        waiting = [f"{line}: {reason}" for line, reason in state.waiting.items()] if state else []
    else:
        component = usd_api.component_state(request.project_path, target.prim)
        waiting = component.waiting if component else []
    return AssetUpdate(report.files, waiting, report.findings)


def _note(request: UsdPublishRequest, findings: list[Finding]) -> str:
    note = request.description
    if findings:
        codes = ", ".join(sorted({finding.code for finding in findings}))
        accepted = f"{codes} accepté : {request.override_reason.strip()}"
        note = f"{note} ({accepted})" if note else accepted
    if request.element:
        # The elements of a task share its numbers and its notes.
        return f"{request.element} : {note}" if note else request.element
    return note
