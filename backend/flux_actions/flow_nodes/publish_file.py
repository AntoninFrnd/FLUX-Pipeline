"""The Flows node that publishes a file, like the Publisher. It is in the pack of the publisher brick: a project
without that brick is not offered a node that cannot run."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import cast

from flux_flows.core.publish_records import publish_record
from flux_flows.nodes.common import as_path
from flux_flows.nodes.contract import NodeContext, NodeError, text_of
from flux_flows.nodes.registry import flow_node, port

from flux_actions.flow_nodes.pipeline import EXEC, EXITS, NodeLogger, Values, flow_project, plan_line


def _publish_args(ctx: NodeContext, inputs: Values, params: Values) -> tuple[Path, str | None, str, str, Path]:
    """(source file, FLUX name asked, user, project name, project folder) of a publish node."""
    source = as_path(ctx, inputs.get("source"), "fichier a publier")
    target = text_of(params.get("target_name")) or None
    context = ctx.context or {}
    project, project_path = flow_project(ctx, None)
    return source, target, text_of(context.get("user")) or "unknown", project, project_path


def _simulate_publish_file(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    from core.publish_store.live_pointer import live_path  # noqa: PLC0415
    from core.publish_store.publish_layout import next_publish_version  # noqa: PLC0415

    from flux_actions.runner import preview_publish_action  # noqa: PLC0415

    source, target, user, project, project_path = _publish_args(ctx, inputs, params)
    logger = cast("logging.Logger", NodeLogger(ctx))
    dest = preview_publish_action(source, project_path, user, project, target, logger=logger)
    if dest is None:
        raise NodeError(f"`{target or source.name}` ne se resout pas dans le projet (nom non conforme aux tokens)")
    rec = publish_record(Path(dest) / (target or source.name))
    ext = rec["ext"] or source.suffix
    version = next_publish_version(Path(dest), rec["name"], ext) if Path(dest).is_dir() else 1
    path = live_path(Path(dest), rec["name"], ext)
    lines = [plan_line("publish", f"publierait {source} comme {rec['name']} v{version:03d} dans {dest}", path)]
    if not source.exists():
        lines.append(plan_line("warn", f"{source} n'existe pas encore", source))
    return {"lines": lines, "outputs": {"publish": publish_record(path, user=user), "path": str(path)}}


@flow_node(
    "flux.publish_file",
    "PublishFile",
    icon="PackagePlus",
    inputs=[
        EXEC,
        port(
            "source",
            "path",
            "Fichier a publier",
            "File to publish",
            "work/demo_char_hero_geo_modeling_main.usd",
            required=True,
        ),
    ],
    outputs=[
        *EXITS,
        port("publish", "publish", "Le publish cree", "The publish made"),
        port("path", "path", "Fichier live publie", "Published live file"),
    ],
    params=[
        port(
            "target_name",
            "str",
            "Nom FLUX du publish (vide : nom du fichier)",
            "FLUX name of the publish (empty: file name)",
            "demo_char_hero_geo_modeling_main.usd",
        ),
        port("description", "str", "Description du publish", "Publish description", "Retake lumiere", default=""),
    ],
    effect=True,
    simulate=_simulate_publish_file,
    shelf=82,
    aliases=["publier", "publish", "version"],
    doc_fr="Publie un fichier dans le layout FLUX (nouvelle vNNN et live), comme le Publisher.",
    doc_en="Publishes a file into the FLUX layout (new vNNN and live), like the Publisher.",
)
def publish_file(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    from features.publisher.api import hearing_warnings  # noqa: PLC0415

    from flux_actions.runner import run_publish_action  # noqa: PLC0415

    source, target, user, project, project_path = _publish_args(ctx, inputs, params)
    if not source.is_file():
        raise NodeError(f"Fichier a publier introuvable : {source}")
    description = text_of(params.get("description"))
    logger = cast("logging.Logger", NodeLogger(ctx))
    with hearing_warnings() as warnings:
        dest = run_publish_action(source, project_path, description, user, project, target, logger=logger)
    if dest is None:
        raise NodeError(f"Le publish de {source.name} a echoue (voir le journal du node)")
    context = ctx.context or {}
    record = publish_record(dest, user=user, date=context.get("date"), time=context.get("time"))
    ctx.log(f"publie : {source} -> {dest}")
    for warning in warnings:
        ctx.log(f"attention : {warning}")
    return {"publish": record, "path": str(dest)}
