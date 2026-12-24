"""runner.py — the opt-in entry point that runs a publish through the engine.

This is the Phase 1 "switch": the legacy router path stays untouched and is
still the default. run_publish_action reproduces that publish through the
declarative action engine instead, so both can be compared and validated
before anything is wired live.

Phase 2 adds two read/preview helpers the generic front form consumes:
  build_publish_form   -> the visible parameters the front renders as fields
  preview_publish_action -> resolve the destination without copying anything
Both reuse the same action and command graph; no logic is duplicated.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from features.publisher.api import PublishError
from flux_core import ActionQuery, OutputRef, Status
from flux_core.action_query import DiffCallback

# Importing the commands package populates the registry before the YAML loads.
from flux_actions import commands as _commands  # noqa: F401  # pyright: ignore[reportUnusedImport]
from flux_actions.catalog import resolve_action_file

# The bundled publish action shipped with Flux.
PUBLISH_ACTION = Path(__file__).parent / "config" / "publish.yml"

# The Maya scene publish action (select -> resolve -> export -> copy).
PUBLISH_MAYA_ACTION = Path(__file__).parent / "config" / "publish_maya.yml"

# The Houdini scene publish action (select -> cook). Houdini writes big caches
# direct-to-dest, so there is no temp file and no copy step (see publish_houdini.yml).
PUBLISH_HOUDINI_ACTION = Path(__file__).parent / "config" / "publish_houdini.yml"

# The texture conform action (conform a file / folder / UDIM set to .tx).
CONFORM_TEXTURE_ACTION = Path(__file__).parent / "config" / "conform_texture.yml"

# The USD proxy generation action (decimate render meshes to purpose=proxy).
GENERATE_PROXY_ACTION = Path(__file__).parent / "config" / "generate_proxy.yml"


# The resolve step name inside publish.yml (last step of a preview run).
_RESOLVE_STEP = "resolve"


def _run_to_end(query: ActionQuery, stop_after: str | None = None) -> Status:
    """Run *query* and wait for it, also from inside a running action.

    A publish action calls the proxy action from its after-publish hook: its own event loop is then running on
    this thread, and asyncio refuses a second one there. The nested action gets a thread of its own.
    """

    def run() -> Status:
        return asyncio.run(query.execute(stop_after=stop_after))

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return run()

    with ThreadPoolExecutor(max_workers=1) as nested:
        return nested.submit(run).result()


def _run_publish(query: ActionQuery) -> Status:
    """Run a publish to its end; a PublishError goes on to the caller, its message is the one the artist reads."""
    status = _run_to_end(query)
    if isinstance(query.failure, PublishError):
        raise query.failure
    return status


def _build_publish_query(
    project_path: Path,
    user: str,
    project_name: str,
    logger: logging.Logger | None,
    on_diff: DiffCallback | None,
) -> ActionQuery:
    """Load publish.yml with the production context snapshot applied."""
    # Context is stored as plain strings so the buffers stay JSON-serialisable.
    context = {
        "project_path": str(project_path),
        "project_name": project_name,
        "user": user,
    }
    return ActionQuery.from_file(resolve_action_file(PUBLISH_ACTION), context=context, logger=logger, on_diff=on_diff)


def run_publish_action(
    source_path: Path,
    project_path: Path,
    description: str,
    user: str,
    project_name: str = "",
    target_name: str | None = None,
    logger: logging.Logger | None = None,
    on_diff: DiffCallback | None = None,
) -> Path | None:
    """Publish a file via the action engine and return the destination path.

    Same inputs and same result as the legacy ``publish_file`` router call, but
    routed through ``publish.yml``. Returns the LIVE path on success, else None.
    ``on_diff`` receives buffer diffs for a future front; it may be omitted.
    """
    query = _build_publish_query(project_path, user, project_name, logger, on_diff)

    # Feed the per-run inputs the action leaves open.
    query.set_parameter("select", "select", "source_path", str(source_path))
    if target_name is not None:
        query.set_parameter("select", "select", "target_name", target_name)
    query.set_parameter("publish", "publish", "description", description)

    status = _run_publish(query)
    if status is not Status.COMPLETED:
        return None

    dest = query.buffer.steps["publish"].commands["publish"].outputs.get("dest_path")
    return Path(dest) if dest is not None else None


def run_maya_publish_action(
    base_name: str,
    extension: str,
    scope: str,
    project_path: Path,
    description: str,
    user: str,
    project_name: str = "",
    port: int | None = None,
    frame_range: list[int] | None = None,
    options: dict[str, Any] | None = None,
    logger: logging.Logger | None = None,
    on_diff: DiffCallback | None = None,
) -> dict[str, Any] | None:
    """Publish the open Maya scene via the action engine.

    Runs publish_maya.yml (select -> resolve -> export -> copy). The scene is
    exported to a temp file by the export step and copied by the same copy step
    the local publish uses. The temp export dir is always removed afterwards.
    Returns ``{"path": <LIVE path>, "warnings": [...]}`` on success, else None.
    """
    context = {
        "project_path": str(project_path),
        "project_name": project_name,
        "user": user,
    }
    query = ActionQuery.from_file(
        resolve_action_file(PUBLISH_MAYA_ACTION), context=context, logger=logger, on_diff=on_diff
    )

    query.set_parameter("select", "select", "base_name", base_name)
    query.set_parameter("select", "select", "extension", extension)
    query.set_parameter("select", "select", "scope", scope)
    if port is not None:
        query.set_parameter("export", "export", "port", port)
    if frame_range is not None:
        query.set_parameter("export", "export", "frame_range", frame_range)
    if options is not None:
        query.set_parameter("export", "export", "options", options)
    query.set_parameter("publish", "publish", "description", description)

    try:
        status = _run_publish(query)
        if status is not Status.COMPLETED:
            return None
        dest = query.buffer.steps["publish"].commands["publish"].outputs.get("dest_path")
        if dest is None:
            return None
        exported = query.buffer.steps["export"].commands["export"].outputs
        return {"path": Path(dest), "warnings": exported["warnings"]}
    finally:
        # The export step created a temp dir; remove it once the copy has read it.
        export_cmd = query.buffer.steps.get("export")
        if export_cmd is not None:
            export_dir = export_cmd.commands["export"].outputs.get("export_dir")
            if export_dir is not None:
                shutil.rmtree(export_dir, ignore_errors=True)


def run_houdini_publish_action(
    base_name: str,
    extension: str,
    project_path: Path,
    description: str,
    user: str,
    project_name: str = "",
    rop_node_path: str | None = None,
    is_sequence: bool = False,
    frame_range: list[int] | None = None,
    frame_padding: int | None = None,
    options: dict[str, Any] | None = None,
    attr_filter: dict[str, Any] | None = None,
    logger: logging.Logger | None = None,
    on_diff: DiffCallback | None = None,
) -> dict[str, Any] | None:
    """Publish the open Houdini scene via the action engine; return the rich result.

    Runs publish_houdini.yml (select -> cook). The cook step reuses
    publish_houdini_rop whole: it reserves the
    immutable vNNN, sets the ROP output, cooks into it and derives LIVE.
    There is no temp file to clean up (Houdini writes direct-to-dest).

    Returns the same shape the legacy endpoint sends the front, so the endpoint
    can hand it back unchanged: ``{"ok", "path", "version", "version_str",
    "rop_node", "is_sequence", "warnings"}``. Returns None when the graph does not complete.
    """
    context = {
        "project_path": str(project_path),
        "project_name": project_name,
        "user": user,
    }
    query = ActionQuery.from_file(
        resolve_action_file(PUBLISH_HOUDINI_ACTION), context=context, logger=logger, on_diff=on_diff
    )

    query.set_parameter("select", "select", "base_name", base_name)
    query.set_parameter("select", "select", "extension", extension)
    if rop_node_path is not None:
        query.set_parameter("select", "select", "rop_node_path", rop_node_path)
    query.set_parameter("select", "select", "is_sequence", is_sequence)
    if frame_range is not None:
        query.set_parameter("cook", "cook", "frame_range", frame_range)
    if frame_padding is not None:
        query.set_parameter("cook", "cook", "frame_padding", frame_padding)
    if options is not None:
        query.set_parameter("cook", "cook", "options", options)
    if attr_filter is not None:
        query.set_parameter("cook", "cook", "attr_filter", attr_filter)
    query.set_parameter("cook", "cook", "description", description)

    status = _run_publish(query)
    if status is not Status.COMPLETED:
        return None

    # The cook command already carries the full legacy result in its outputs.
    outputs = query.buffer.steps["cook"].commands["cook"].outputs
    dest = outputs.get("dest_path")
    if dest is None:
        return None
    return {
        "ok": True,
        "path": str(dest),
        "version": outputs.get("version"),
        "version_str": outputs.get("version_str"),
        "rop_node": outputs.get("rop_node"),
        "is_sequence": outputs.get("is_sequence", is_sequence),
        "warnings": outputs["warnings"],
    }


def run_conform_texture_action(
    source: Path,
    out_dir: Path | None = None,
    colorconvert: bool = True,
    color_in: str | None = None,
    color_out: str | None = None,
    force: bool = False,
    logger: logging.Logger | None = None,
    on_diff: DiffCallback | None = None,
) -> dict[str, Any] | None:
    """Conform a texture / UDIM set to .tx via the action engine.

    ``source`` may be one file, a folder, or a UDIM pattern ("<UDIM>"). Returns
    the conform command outputs (``tx_paths`` plus converted/skipped/ignored
    counts), or None when the graph does not complete.
    """
    query = ActionQuery.from_file(
        resolve_action_file(CONFORM_TEXTURE_ACTION), context={}, logger=logger, on_diff=on_diff
    )

    query.set_parameter("conform", "conform", "source", str(source))
    if out_dir is not None:
        query.set_parameter("conform", "conform", "out_dir", str(out_dir))
    query.set_parameter("conform", "conform", "colorconvert", colorconvert)
    if color_in is not None:
        query.set_parameter("conform", "conform", "color_in", color_in)
    if color_out is not None:
        query.set_parameter("conform", "conform", "color_out", color_out)
    query.set_parameter("conform", "conform", "force", force)

    status = _run_to_end(query)
    if status is not Status.COMPLETED:
        return None
    return dict(query.buffer.steps["conform"].commands["conform"].outputs)


def run_generate_proxy_action(
    source: Path,
    out: Path | None = None,
    target_reduction: float | None = None,
    min_tris: int | None = None,
    force: bool = False,
    logger: logging.Logger | None = None,
    on_diff: DiffCallback | None = None,
) -> dict[str, Any] | None:
    """Generate USD purpose=proxy geometry via the action engine.

    Returns the proxy command outputs (``proxy_path`` plus mesh / triangle
    counts), or None when the graph does not complete. Raises what stopped the proxy command.
    """
    query = ActionQuery.from_file(
        resolve_action_file(GENERATE_PROXY_ACTION), context={}, logger=logger, on_diff=on_diff
    )

    query.set_parameter("proxy", "proxy", "source", str(source))
    if out is not None:
        query.set_parameter("proxy", "proxy", "out", str(out))
    if target_reduction is not None:
        query.set_parameter("proxy", "proxy", "target_reduction", target_reduction)
    if min_tris is not None:
        query.set_parameter("proxy", "proxy", "min_tris", min_tris)
    query.set_parameter("proxy", "proxy", "force", force)

    status = _run_to_end(query)
    if query.failure is not None:
        raise query.failure
    if status is not Status.COMPLETED:
        return None
    return dict(query.buffer.steps["proxy"].commands["proxy"].outputs)


def build_publish_form() -> list[dict[str, Any]]:
    """Return the user-facing fields of the publish action, in run order.

    The front renders this list directly: one field per entry, driven by the
    parameter's declared ``type``/``label`` with no per-feature form code. A
    parameter is a user field when it is not hidden and its value is not wired
    from another command's output (an OutputRef is machine-fed, never typed).
    """
    query = ActionQuery.from_file(resolve_action_file(PUBLISH_ACTION))
    fields: list[dict[str, Any]] = []
    for step in query.buffer.ordered_steps():
        for cmd_name, cmd in step.commands.items():
            for param in cmd.parameters.values():
                if param.hide or isinstance(param.value, OutputRef):
                    continue
                data = param.serialize()
                # Address a field unambiguously: step / command / parameter.
                data["step"] = step.name
                data["command"] = cmd_name
                fields.append(data)
    return fields


def preview_publish_action(
    source_path: Path,
    project_path: Path,
    user: str,
    project_name: str = "",
    target_name: str | None = None,
    logger: logging.Logger | None = None,
) -> Path | None:
    """Resolve where a publish would land, without copying anything.

    Runs the same graph as ``run_publish_action`` but stops after the resolve
    step, so this is the first real consumer of ``build_output_path``. Returns
    the destination folder, or None when the inputs do not resolve yet.
    """
    query = _build_publish_query(project_path, user, project_name, logger, None)

    query.set_parameter("select", "select", "source_path", str(source_path))
    if target_name is not None:
        query.set_parameter("select", "select", "target_name", target_name)

    status = _run_to_end(query, stop_after=_RESOLVE_STEP)
    if status is not Status.COMPLETED:
        return None

    output_path = query.buffer.steps[_RESOLVE_STEP].commands["output"].outputs.get("output_path")
    return Path(output_path) if output_path is not None else None
