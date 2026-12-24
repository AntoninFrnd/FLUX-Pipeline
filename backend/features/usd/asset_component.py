"""Assemble the USD of an asset from the live files of its departments, after one of them has published.

The component normally follows the `live/` paths. When a new version breaks another department (a part removed from the
model, a rig not redone yet), it is written with the versions that last went together, and goes back to `live/` by
itself once everything fits. The component carries this in its own `customLayerData.flux`: a second file could
contradict it.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

import os
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from core.publish_store import publish_layout
from core.publish_store.live_pointer import TMP_PREFIX
from flux_naming import layout
from flux_naming.constants import LIVE_LABEL, PRODUCT_COMPONENT
from flux_naming.naming import FileTokens, build_product_filename, get_base_name
from flux_runtime.files import retry_refused
from flux_runtime.logs import get_logger
from flux_usd import BuildReport, ComponentPlan, Finding, Level, UsdFileError, build_component
from pxr import Sdf, Tf, Vt

from features.usd.department_versions import (
    STEPS,
    USD_FORMAT,
    asset_tokens,
    department_line,
    read_made_on,
    version_file,
)

log = get_logger(__name__)

MAIN_ASSEMBLY = "main"


@dataclass(frozen=True)
class ComponentState:
    """What a component says of itself."""

    versions: dict[str, str]
    """The version of each department, the last time they all went together."""
    waiting: list[str] = field(default_factory=list[str])
    """Why the component is held on these versions, empty when it follows `live/`."""


@dataclass(frozen=True)
class _Published:
    version: str
    file: Path


def assemble_asset(project: Path, name: str) -> BuildReport:
    """Write the component of the asset *name*, and answer what was written and every problem found.

    Files and a blocking finding together mean that the component is held on older versions. No file means that nothing
    changed on disk. Raises ValueError when the project does not know the asset, UsdFileError when a file cannot be
    written.
    """
    asset = asset_tokens(project, name)
    while True:
        live = _live_departments(project, asset)
        report = _assemble(project, asset, live)
        # Two departments may publish at the same time: the last to write must have seen the work of the other.
        if _live_departments(project, asset) == live:
            return report


def component_state(project: Path, name: str) -> ComponentState | None:
    """What the component of the asset *name* holds and waits for, None when it was never written."""
    return _read_state(_component_file(project, asset_tokens(project, name)))


# ── Where things are ───────────────────────────────────────────────────────────


def _component_file(project: Path, asset: FileTokens) -> Path:
    base = get_base_name(build_product_filename(asset, PRODUCT_COMPONENT))
    folder = layout.product_dir(project, asset, PRODUCT_COMPONENT) / MAIN_ASSEMBLY
    return folder / f"{base}_{MAIN_ASSEMBLY}.usda"


def _live_departments(project: Path, asset: FileTokens) -> dict[str, _Published]:
    """The live file of each department that has published."""
    live: dict[str, _Published] = {}
    for department in STEPS:
        folder, base = department_line(project, asset, department)
        file = publish_layout.find_live_file(folder, base, USD_FORMAT)
        if file is not None:
            # A damaged pointer names no version: it still goes to the build, which says that it cannot be read.
            version = publish_layout.live_version_label(folder, base, USD_FORMAT) or LIVE_LABEL
            live[department] = _Published(version, file)
    return live


# ── Build ──────────────────────────────────────────────────────────────────────


def _assemble(project: Path, asset: FileTokens, live: dict[str, _Published]) -> BuildReport:
    if "geometry" not in live:
        message = "no model is published yet: there is nothing to assemble"
        return BuildReport([], [Finding(Level.WARNING, "noGeometry", asset["name"], message)])

    component = _component_file(project, asset)
    files = {department: published.file for department, published in live.items()}
    versions = {department: published.version for department, published in live.items()}
    plan = _plan(asset, component, files, _made_on(project, asset, versions))
    report = _write_component(plan, component, ComponentState(versions))
    if report.files:
        return report
    return _hold(project, asset, report.findings)


def _hold(project: Path, asset: FileTokens, findings: list[Finding]) -> BuildReport:
    """Write the component with the versions that last went together; *findings* say why the live ones do not."""
    component = _component_file(project, asset)
    state = _read_state(component)
    if state is None:
        return BuildReport([], findings)

    files: dict[str, Path] = {}
    for department, version in state.versions.items():
        file = version_file(project, asset, department, version)
        if file is None:
            log.warning("%s cannot be held: %s of %s is gone", component.name, version, department)
            return BuildReport([], findings)
        files[department] = file

    waiting = [f"{finding.code}: {finding.message}" for finding in findings if finding.level is Level.BLOCKING]
    # These versions did go together: a check added since then must not leave the broken ones on screen.
    plan = _plan(asset, component, files, _made_on(project, asset, state.versions), use_now=True)
    held = _write_component(plan, component, ComponentState(state.versions, waiting))
    return BuildReport(held.files, findings)


def _made_on(project: Path, asset: FileTokens, versions: dict[str, str]) -> dict[str, dict[str, Path]]:
    """For each department, the version files it was made on. One that is gone is left out: it cannot be compared."""
    made_on: dict[str, dict[str, Path]] = {}
    for department, version in versions.items():
        file = version_file(project, asset, department, version)
        if file is None:
            continue
        sources: dict[str, Path] = {}
        for source, source_version in read_made_on(file).items():
            source_file = version_file(project, asset, source, source_version)
            if source_file is not None:
                sources[source] = source_file
        if sources:
            made_on[department] = sources
    return made_on


def _plan(
    asset: FileTokens,
    component: Path,
    files: dict[str, Path],
    made_on: dict[str, dict[str, Path]],
    *,
    use_now: bool = False,
) -> ComponentPlan:
    return ComponentPlan(
        name=asset["name"],
        file_stem=component.stem,
        geometry=files["geometry"],
        rig=files.get("rig"),
        groom=files.get("groom"),
        look=files.get("look"),
        made_on=made_on,
        use_now=use_now,
    )


def _write_component(plan: ComponentPlan, component: Path, state: ComponentState) -> BuildReport:
    """Build *plan* with its *state* written in, then put it in place: nobody reads a component without its state."""
    # Beside the final folder, at the same depth: the relative paths are already right. Not a folder of `tempfile`,
    # whose files stay closed to the other artists of a shared drive once moved.
    staging = component.parent.with_name(f"{TMP_PREFIX}{uuid.uuid4().hex}")
    try:
        staging.mkdir(parents=True)
        report = build_component(plan, staging)
        if not report.files:
            return report

        _write_state(staging / component.name, state)
        component.parent.mkdir(exist_ok=True)
        # The component last: it must never load a payload that is not there yet.
        payload = _move(staging / Path(report.files[1]).name, component.parent)
        return BuildReport([_move(staging / component.name, component.parent), payload], report.findings)
    except (Tf.ErrorException, OSError) as exc:
        raise UsdFileError(f"{component} cannot be written: {exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _move(file: Path, folder: Path) -> str:
    target = folder / file.name
    retry_refused(lambda: os.replace(file, target))
    return str(target)


# ── State ──────────────────────────────────────────────────────────────────────


def _write_state(component: Path, state: ComponentState) -> None:
    layer = Sdf.Layer.OpenAsAnonymous(str(component))
    layer.customLayerData = {"flux": {"versions": state.versions, "waiting": Vt.StringArray(state.waiting)}}
    layer.Export(str(component))


def _read_state(component: Path) -> ComponentState | None:
    if not component.is_file():
        return None
    try:
        layer = Sdf.Layer.OpenAsAnonymous(str(component), metadataOnly=True)
    except Tf.ErrorException as exc:
        log.warning("Unreadable component %s: %s", component, exc)
        return None
    flux = layer.customLayerData.get("flux")
    if not flux:
        return None
    return ComponentState(dict(flux["versions"]), list(flux["waiting"]))
