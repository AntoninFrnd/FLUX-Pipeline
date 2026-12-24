"""Publish one department of an asset as USD: export, clean and check, store, then assemble the asset.

The check comes before the store: a file that would break the asset is never published, and a doubtful one needs a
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
from flux_naming.naming import parse_filename
from flux_publisher import Publisher, PublishError, PublishJournal, PublishStore

from features.usd import api as usd_api

if TYPE_CHECKING:
    from flux_usd import Finding

# The step where each department publishes.
_STEPS = {"model": "geo", "look": "shading", "rig": "rig"}


def steps_of_departments() -> dict[str, str]:
    """The step where each department publishes."""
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


@dataclass(frozen=True)
class SceneExport:
    """What the software answered, beside the file it wrote."""

    warnings: list[str]
    loaded: list[str]
    """The USD files that the scene had loaded: they tell what the department was made on."""


@dataclass(frozen=True)
class AssetUpdate:
    """What the assembled asset became after the publish."""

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
    """None when the asset did not change: the last warning says why."""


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

    Raises ValueError when the request does not name a department of a known asset, UsdPublishRefusedError when the
    check refuses, PublishError when a file cannot be read or written, and what *export* raises.
    """
    name = _asset_name(request)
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
        problems = usd_api.prepare_department(request.project_path, request.department, name, exported, prepared)
        findings = _name_publish(problems, prepared, request.filename)
        _refuse_problems(findings, request.override_reason)

        made_on = usd_api.find_made_on(request.project_path, name, request.department, scene.loaded)
        if made_on:
            usd_api.write_made_on(prepared, made_on)
        return _store(request, prepared, folder, scene, findings, store, journal)
    except usd_api.UsdFileError as exc:
        raise PublishError(str(exc)) from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _asset_name(request: UsdPublishRequest) -> str:
    slots = parse_filename(request.filename)
    if slots is None or slots.get("is_shot"):
        raise ValueError(f"Ce nom n'est pas celui d'un asset : {request.filename}")
    if _STEPS.get(request.department) != slots["step"]:
        raise ValueError(f"Le step {slots['step']} ne publie pas le département {request.department}")
    if not usd_api.is_known_asset(request.project_path, slots["name"]):
        raise ValueError(f"Asset inconnu du projet : {slots['name']}")
    return slots["name"]


def _name_publish(findings: list[Finding], prepared: Path, filename: str) -> list[Finding]:
    """The same findings, about the publish instead of its temporary file, which the artist never sees."""
    named: list[Finding] = []
    for finding in findings:
        is_about_file = finding.where == str(prepared)
        named.append(replace(finding, where=filename) if is_about_file else finding)
    return named


def _refuse_problems(findings: list[Finding], reason: str) -> None:
    is_blocked = any(finding.level == "blocking" for finding in findings)
    if is_blocked or (findings and not reason.strip()):
        raise UsdPublishRefusedError(findings, needs_reason=not is_blocked)


def _store(
    request: UsdPublishRequest,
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
        )
    except (PublishError, OSError) as exc:
        # Without a version nothing is published; with one, only live stayed behind.
        if not versions:
            raise PublishError(str(exc)) from exc
        problem = str(exc)
        if isinstance(exc, OSError):
            problem = f"{versions[0].parent.name} est publiée, mais son fichier live ne se lit pas : {exc}"

    warnings = [*scene.warnings, *_hook_warnings(request, hooks)]
    published = versions[0]
    return UsdPublished(published, published.parent.name, problem, warnings, findings, _asset_update(request, hooks))


def _hook_warnings(request: UsdPublishRequest, hooks: dict[str, Any]) -> list[str]:
    """What did not follow the publish, which stands."""
    warnings: list[str] = []
    if hooks["proxy_problem"]:
        warnings.append(f"Le proxy n'a pas été créé : {hooks['proxy_problem']}")
    if hooks["asset_problem"]:
        warnings.append(f"L'asset n'a pas été assemblé : {hooks['asset_problem']}")
    elif hooks["asset"] is None:
        used = usd_api.base_in_asset(request.project_path, _asset_name(request), _STEPS[request.department])
        warnings.append(f"Ce publish n'entre pas dans l'asset, qui utilise {used}")
    return warnings


def _asset_update(request: UsdPublishRequest, hooks: dict[str, Any]) -> AssetUpdate | None:
    report = hooks["asset"]
    if report is None:
        return None
    state = usd_api.component_state(request.project_path, _asset_name(request))
    return AssetUpdate(report.files, state.waiting if state else [], report.findings)


def _note(request: UsdPublishRequest, findings: list[Finding]) -> str:
    if not findings:
        return request.description
    codes = ", ".join(sorted({finding.code for finding in findings}))
    accepted = f"{codes} accepté : {request.override_reason.strip()}"
    return f"{request.description} ({accepted})" if request.description else accepted
