# call_function.py - any public function of the FLUX code as a node (B6, 2026-09-28).
#
# The Graph YAML editor offers every public function of backend/features, core and
# dcc (catalog.list_functions). Such a node is this command with ``function`` set to
# "package.module:name" and one parameter per argument of the function (YAML-only
# parameters, the engine accepts them). An argument left empty takes, in order, the
# action context value of the same name (project_path, user...), then its default.
# A dict result becomes the node outputs, anything else is the output "result".

from __future__ import annotations

import asyncio
import importlib
import inspect
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any, Dict

from flux_core import CommandBase, register


# Only FLUX's own packages (01 §16; v1 guard decided by 2026-10-23): a team copy
# of an action YAML cannot import os, subprocess or any other module.
ALLOWED_PACKAGES = ("features", "core", "dcc", "flux_naming")

# Modules that left for a brick (bricks step 7). A saved flow or action that still names one is read
# through the feature's door, which kept the function names (rewrite at load time, decision 2026-12-14).
MOVED_MODULES = {
    "features.accounts.alias_views": "features.accounts.api",
    "features.accounts.aliases": "features.accounts.api",
    "features.accounts.identity": "features.accounts.api",
    "features.accounts.local_identity": "features.accounts.api",
    "features.accounts.passwords": "features.accounts.api",
    "features.accounts.rename": "features.accounts.api",
    "features.activity.activity_reader": "features.activity.api",
    "features.activity.activity_writer": "features.activity.api",
    "features.activity.chat_manager": "features.activity.api",
    "features.activity.history": "features.activity.api",
    "features.activity.notifications": "features.activity.api",
    "features.calendar.calendar_store": "features.calendar.api",
    "features.calendar.publishes": "features.calendar.api",
    "features.dispatcher.config": "features.dispatcher.api",
    "features.dispatcher.jobs": "features.dispatcher.api",
    "features.dispatcher.local_backend": "features.dispatcher.api",
    "features.houdini_work.autosave": "features.houdini_work.api",
    "features.houdini_work.backup_cleaner": "features.houdini_work.api",
    "features.houdini_work.render_sync": "features.houdini_work.api",
    "features.houdini_work.work_store": "features.houdini_work.api",
    "features.importer.file_browser": "features.importer.api",
    "features.importer.import_tracking": "features.importer.api",
    "features.importer.importer_resolve": "features.importer.api",
    "features.launcher.bridges": "features.launcher.api",
    "features.launcher.launcher_core": "features.launcher.api",
    "features.production.archive": "features.production.api",
    "features.review.keyframe": "features.review.api",
    "features.roles.project_roles": "features.roles.api",
    "features.roles.sup_entry": "features.roles.api",
    "features.settings.advanced": "features.settings.api",
    "features.system.disk_usage": "features.system.api",
    "features.system.flows_doc": "features.system.api",
    "features.system.manual": "features.system.api",
    "features.system.pipeline_index": "features.system.api",
    "features.system.uninstall": "features.system.api",
    "features.team.files": "features.team.api",
    "features.team.mutes": "features.team.api",
    "features.team.team_meta": "features.team.api",
    "features.production.disk_scan": "features.production.api",
    "features.production.lock": "features.production.api",
    "features.production.montage_export": "features.production.api",
    "features.production.production_store": "features.production.api",
    "features.production.reconcile": "features.production.api",
    "features.production.ref_media": "features.production.api",
    "features.production.rename": "features.production.api",
    "features.production.scan_cache": "features.production.api",
    "features.production.sync": "features.production.api",
    "features.publisher.destination_preview": "features.publisher.api",
    "features.publisher.publish_core": "features.publisher.api",
    "features.publisher.publish_note": "features.publisher.api",
    "features.publisher.texture_conform": "features.publisher.api",
    "features.shelf_manager.shelf_core": "features.shelf_manager.api",
    "features.shelf_manager.stale_cleanup": "features.shelf_manager.api",
    "features.shelf_manager.zbrush_ui": "features.shelf_manager.api",
    "features.folder_manager.asset_creator": "features.folder_manager.api",
    "features.folder_manager.houdini_render_scene": "features.folder_manager.api",
    "features.folder_manager.houdini_scene_template": "features.folder_manager.api",
    "features.folder_manager.locks": "features.folder_manager.api",
    "features.folder_manager.preset_manager": "features.folder_manager.api",
    "features.folder_manager.project_config": "features.folder_manager.api",
    "features.folder_manager.project_init": "features.folder_manager.api",
    "features.folder_manager.relative_path": "features.folder_manager.api",
    "features.folder_manager.seq_shot_creator": "features.folder_manager.api",
    "features.folder_manager.sequence_template": "features.folder_manager.api",
    "features.render.exit_codes": "features.render.api",
    "features.render.farm_limits": "features.render.api",
    "features.render.farm_paths": "features.render.api",
    "features.render.farm_targets": "features.render.api",
    "features.render.freeze": "features.render.api",
    "features.render.image_sequence": "features.render.api",
    "features.render.job_builder": "features.render.api",
    "features.render.studio_env": "features.render.api",
    "features.render.team_settings": "features.render.api",
    "features.render.tractor_bridge": "features.render.api",
    "features.notify.bot_host": "features.notify.api",
    "features.notify.bot_secret": "features.notify.api",
    "features.notify.channels": "features.notify.api",
    "features.notify.channels.discord": "features.notify.api",
    "features.notify.discord_bot": "features.notify.api",
    "features.notify.dispatch": "features.notify.api",
    "features.notify.dm_actions": "features.notify.api",
    "features.notify.events": "features.notify.api",
    "features.notify.hooks": "features.notify.api",
    "features.notify.outbox": "features.notify.api",
    "features.notify.relay_secrets": "features.notify.api",
    "features.notify.store": "features.notify.api",
}

log = logging.getLogger(__name__)


def check_function_ref(ref: str) -> tuple:
    """(module, name) of a "package.module:name" inside ALLOWED_PACKAGES, else ValueError."""
    module_name, _, func_name = (ref or "").partition(":")
    if not module_name or not func_name or func_name.startswith("_"):
        raise ValueError(f"fonction invalide: {ref!r} (attendu package.module:nom)")
    parts = module_name.split(".")
    if parts[0] not in ALLOWED_PACKAGES or any(not p or p.startswith("_") for p in parts):
        raise ValueError(f"fonction refusee: {ref!r} (seuls les packages FLUX "
                         f"{', '.join(ALLOWED_PACKAGES)} sont permis)")
    return module_name, func_name


def resolve_function(ref: str) -> Callable[..., Any]:
    """The function named "package.module:name"; ValueError when not found or outside ALLOWED_PACKAGES.

    A module that left for a brick is read through its door (MOVED_MODULES), with a warning.
    """
    module_name, func_name = check_function_ref(ref)

    door = MOVED_MODULES.get(module_name)
    if door is not None:
        log.warning("call_function: %s has moved, read as %s:%s (update the flow)", ref, door, func_name)
        module_name = door

    func = getattr(importlib.import_module(module_name), func_name, None)
    if not callable(func):
        raise ValueError(f"fonction introuvable: {ref!r}")
    return func


def _coerce(value: Any, annotation: Any) -> Any:
    """A text typed in the graph becomes what the annotation asks (Path, int, float, bool)."""
    if not isinstance(value, str) or annotation is inspect.Parameter.empty:
        return value
    text = annotation if isinstance(annotation, str) else getattr(annotation, "__name__", str(annotation))
    try:
        if "Path" in text:
            return Path(value)
        if text.startswith("bool"):
            return value.strip().lower() in ("1", "true", "oui", "yes", "on")
        if text.startswith("int"):
            return int(value)
        if text.startswith("float"):
            return float(value)
    except ValueError:
        return value
    return value


@register("call_function")
class CallFunction(CommandBase):
    """Run one function of the FLUX code; its arguments are the node inputs."""
    doc_fr = 'Lance une fonction du code de FLUX ; ses arguments sont les entrees du node.'

    parameters = {
        "function": {
            "type": "str",
            "label": "Fonction",
            "tooltip": "package.module:nom, choisie dans le catalogue",
        },
    }

    async def run(self, parameters: Dict[str, Any], action_query: Any, logger: logging.Logger) -> Dict[str, Any]:
        func = resolve_function(parameters.get("function", ""))
        context = getattr(action_query.buffer, "context", {}) or {}
        kwargs: Dict[str, Any] = {}
        for name, arg in inspect.signature(func).parameters.items():
            if arg.kind in (arg.VAR_POSITIONAL, arg.VAR_KEYWORD):
                continue
            value = parameters.get(name)
            if value is None and name in context:
                value = context[name]
            if value is not None:
                kwargs[name] = _coerce(value, arg.annotation)
        logger.info("call_function: %s(%s)", parameters["function"], ", ".join(kwargs))
        if inspect.iscoroutinefunction(func):
            result = await func(**kwargs)
        else:
            result = await asyncio.to_thread(func, **kwargs)
        if isinstance(result, dict) and all(isinstance(k, str) for k in result):
            return dict(result)
        return {"result": result}
