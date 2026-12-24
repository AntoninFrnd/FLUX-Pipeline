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

from dataclasses import dataclass, field
from pathlib import Path

from core.publish_store import publish_layout
from flux_naming import layout
from flux_naming.constants import LIVE_LABEL
from flux_naming.naming import FileTokens
from flux_runtime.logs import get_logger
from flux_usd import BuildReport, ComponentPlan, Finding, Level, build_component
from pxr import Sdf, Tf, Vt

from features.usd import _assembling as assembling
from features.usd.component_file import asset_tokens
from features.usd.department_versions import (
    STEPS,
    USD_FORMAT,
    department_line,
    read_made_on,
    version_file,
)

log = get_logger(__name__)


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
        report = _assemble(project, asset, live, use_now=False)
        # Two departments may publish at the same time: the last to write must have seen the work of the other.
        if _live_departments(project, asset) == live:
            return report


def use_live_versions(project: Path, name: str) -> BuildReport:
    """Write the component with the live versions although some do not go together: somebody has decided it.

    The next publish is checked as usual. Raises like `assemble_asset`.
    """
    asset = asset_tokens(project, name)
    return _assemble(project, asset, _live_departments(project, asset), use_now=True)


def component_state(project: Path, name: str) -> ComponentState | None:
    """What the component of the asset *name* holds and waits for, None when it was never written."""
    return _read_state(layout.usd_entry_file(project, asset_tokens(project, name)))


# ── Where things are ───────────────────────────────────────────────────────────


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


def _assemble(project: Path, asset: FileTokens, live: dict[str, _Published], *, use_now: bool) -> BuildReport:
    if "geometry" not in live:
        message = "no model is published yet: there is nothing to assemble"
        return BuildReport([], [Finding(Level.WARNING, "noGeometry", asset["name"], message)])

    component = layout.usd_entry_file(project, asset)
    files = {department: published.file for department, published in live.items()}
    versions = {department: published.version for department, published in live.items()}
    plan = _plan(asset, component, files, _made_on(project, asset, versions), use_now=use_now)
    report = _write_component(plan, component, ComponentState(versions))
    if report.files:
        return report
    return _hold(project, asset, report.findings)


def _hold(project: Path, asset: FileTokens, findings: list[Finding]) -> BuildReport:
    """Write the component with the versions that last went together; *findings* say why the live ones do not."""
    component = layout.usd_entry_file(project, asset)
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
    use_now: bool,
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
    with assembling.staging_folder(component) as staging:
        report = build_component(plan, staging)
        if not report.files:
            return report
        _write_state(Path(report.files[0]), state)
        # Whether the departments have moved since is looked at by `assemble_asset`, once the files are there.
        files = assembling.put_in_place(report.files, component, lambda: True)
    return BuildReport(files or [], report.findings)


# ── State ──────────────────────────────────────────────────────────────────────


def _write_state(component: Path, state: ComponentState) -> None:
    assembling.write_notes(component, {"versions": state.versions, "waiting": Vt.StringArray(state.waiting)})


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
