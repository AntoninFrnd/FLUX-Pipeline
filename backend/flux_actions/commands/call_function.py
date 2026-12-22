"""call_function.py - any public function of the FLUX code as a node (B6, 2026-09-28).

The Graph YAML editor offers every public function of backend/features, core and
dcc (catalog.list_functions). Such a node is this command with ``function`` set to
"package.module:name" and one parameter per argument of the function (YAML-only
parameters, the engine accepts them). An argument left empty takes, in order, the
action context value of the same name (project_path, user...), then its default.
A dict result becomes the node outputs, anything else is the output "result".
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from flux_core import ActionQuery, CommandBase, register

# Only FLUX's own packages (01 §16; v1 guard decided by 2026-10-23): a team copy
# of an action YAML cannot import os, subprocess or any other module.
ALLOWED_PACKAGES = ("features", "core", "dcc", "flux_naming")

# A module that left for a brick is gone: the files that still name it are rewritten by this command.
MIGRATE_COMMAND = "python -m flux_actions.migrate_functions <FLUX_ROOT>"


def check_function_ref(ref: str) -> tuple[str, str]:
    """(module, name) of a "package.module:name" inside ALLOWED_PACKAGES, else ValueError."""
    module_name, _, func_name = (ref or "").partition(":")
    if not module_name or not func_name or func_name.startswith("_"):
        raise ValueError(f"fonction invalide: {ref!r} (attendu package.module:nom)")
    # Every part is checked: a private or empty one could reach outside the FLUX packages.
    parts = module_name.split(".")
    refused = parts[0] not in ALLOWED_PACKAGES
    for part in parts:
        if not part or part.startswith("_"):
            refused = True
    if refused:
        raise ValueError(
            f"fonction refusee: {ref!r} (seuls les packages FLUX {', '.join(ALLOWED_PACKAGES)} sont permis)"
        )
    return module_name, func_name


def resolve_function(ref: str) -> Callable[..., Any]:
    """The function named "package.module:name"; ValueError when not found or outside ALLOWED_PACKAGES."""
    module_name, func_name = check_function_ref(ref)
    try:
        func = getattr(importlib.import_module(module_name), func_name, None)
    except ModuleNotFoundError as exc:
        if exc.name is None or not f"{module_name}.".startswith(f"{exc.name}."):
            raise  # the module is there, something it imports is not
        func = None
    if not callable(func):
        raise ValueError(
            f"fonction introuvable: {ref!r} (ancienne reference ? {MIGRATE_COMMAND} liste et reecrit celles d'un pipe)"
        )
    return func


def coerce_argument(value: object, annotation: object) -> object:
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

    doc_fr = "Lance une fonction du code de FLUX ; ses arguments sont les entrees du node."

    parameters = {
        "function": {
            "type": "str",
            "label": "Fonction",
            "tooltip": "package.module:nom, choisie dans le catalogue",
        },
    }

    async def run(
        self, parameters: dict[str, Any], action_query: ActionQuery, logger: logging.Logger
    ) -> dict[str, Any]:
        func = resolve_function(parameters.get("function", ""))
        context = getattr(action_query.buffer, "context", {}) or {}
        kwargs: dict[str, Any] = {}
        for name, arg in inspect.signature(func).parameters.items():
            if arg.kind in (arg.VAR_POSITIONAL, arg.VAR_KEYWORD):
                continue
            value = parameters.get(name)
            if value is None and name in context:
                value = context[name]
            if value is not None:
                kwargs[name] = coerce_argument(value, arg.annotation)
        logger.info("call_function: %s(%s)", parameters["function"], ", ".join(kwargs))
        if inspect.iscoroutinefunction(func):
            result = await func(**kwargs)
        else:
            result = await asyncio.to_thread(func, **kwargs)
        if isinstance(result, dict):
            outputs = cast("dict[object, object]", result)
            if all(isinstance(key, str) for key in outputs):
                return dict(cast("dict[str, Any]", outputs))
        return {"result": result}
