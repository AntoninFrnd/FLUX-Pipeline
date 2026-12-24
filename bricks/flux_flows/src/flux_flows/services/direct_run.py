"""Run one flow by its name, without the editor, and wait for its end (ADR 0100 point 1).

The Python door behind `flux flows run` (cli.py): the same rules as the app's Run button, so a
script cannot do what the editor refuses. A real run takes the active version (a flow not active
is refused); a dry run takes the saved working file; forcing a frozen version or a dry run needs
the TD box, as in the editor. The host plugs the node packs before calling it: this module wires
nothing.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from flux_flows.infrastructure import locations, runs, store
from flux_flows.services import engine, rights
from flux_flows.core.model import Flow, InterfaceInput
from flux_flows.nodes.contract import NodeError
from flux_flows.nodes.data import cast_literal

LIST_SEPARATOR = ","


class FlowRunError(Exception):
    """The run could not start: unknown flow, not active, missing box, bad input value."""


def run_flow(
    name: str,
    *,
    project: str | None = None,
    values: Mapping[str, str] | None = None,
    dry: bool = False,
    version: int | None = None,
) -> dict[str, Any]:
    """Run the flow *name* as the user of this workstation and return its run record.

    *values* are the interface inputs as typed text, cast to each input's type. The record says
    how the run ended (``status`` ok, error, refused, skipped, cancelled); FlowRunError means it
    never started.
    """
    current = rights.current_rights()
    user = current["user"]

    try:
        roots = locations.roots_for(user=user, project=project)
        scope = store.resolve(roots, name)
        if scope is None:
            raise FlowRunError(f"flow {name} introuvable")

        # Only a TD tries a flow out or runs a version other than the active one (editor rule).
        if dry or version is not None:
            rights.check(current, rights.DRAFT, scope)

        flow, version = _pick_flow(roots, scope, name, dry=dry, version=version)
    except ValueError as exc:  # store, schema, rights and project name errors are all ValueError
        raise FlowRunError(str(exc)) from exc

    run = engine.Run(
        flow,
        scope=scope,
        project=project,
        user=user,
        mode="dry" if dry else "real",
        version=version,
        values=_typed_values(flow, values or {}),
        folder=runs.runs_dir(scope, project=project, user=user),
    )
    return asyncio.run(_submit_and_wait(run))


def _pick_flow(
    roots: Mapping[str, Path | None], scope: str, name: str, *, dry: bool, version: int | None
) -> tuple[Flow, int | None]:
    """The flow document to run and its version (None = the working or shipped file)."""
    if dry or version is not None:
        return store.read_flow(roots, scope, name, version)["flow"], version

    state = store.read_flow(roots, scope, name)["state"]
    active_version = state.get("active_version")
    if not state.get("active") or not active_version:
        raise FlowRunError(f"flow {name} non actif : active-le dans l'editeur, ou lance un essai a blanc (--dry)")

    return store.read_flow(roots, scope, name, int(active_version))["flow"], int(active_version)


def _typed_values(flow: Flow, values: Mapping[str, str]) -> dict[str, Any]:
    """Cast each typed text to the type of its interface input; a list is comma separated."""
    inputs: dict[str, InterfaceInput] = {declared.id: declared for declared in flow.interface.inputs}
    typed: dict[str, Any] = {}

    for key, text in values.items():
        declared = inputs.get(key)
        if declared is None:
            known = ", ".join(sorted(inputs)) or "aucune"
            raise FlowRunError(f"entree inconnue `{key}` (entrees du flow : {known})")

        if declared.type.startswith("list["):
            typed[key] = [item.strip() for item in text.split(LIST_SEPARATOR) if item.strip()]
            continue

        try:
            typed[key] = cast_literal(declared.type, text)
        except NodeError as exc:
            raise FlowRunError(f"entree `{key}` : {exc}") from exc

    return typed


async def _submit_and_wait(run: engine.Run) -> dict[str, Any]:
    """Admit the run on this loop's manager and wait for its record to close."""
    manager = engine.manager()
    await manager.submit(run)
    return await manager.wait(run.run_id)
