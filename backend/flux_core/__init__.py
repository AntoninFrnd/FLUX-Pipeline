# flux_core — declarative action engine (YAML steps -> Python commands).
#
# Pure core: zero dependency on any DCC. DCC packages (flux_maya, flux_houdini,
# ...) import flux_core, never the other way round. The public surface exported
# here is the compat contract other layers rely on; treat it like pipe_core.py
# and never break it without checking every consumer (gitnexus impact).

from __future__ import annotations

from .action_query import ActionQuery
from .buffers import (
    ActionBuffer,
    CommandBuffer,
    OutputRef,
    ParameterBuffer,
    StepBuffer,
    diff_dicts,
)
from .command_base import CommandBase
from .loader import (
    ActionLoadError,
    ActionSchemaError,
    build_action_buffer,
    load_action,
)
from .parameters import ParameterCastError, cast_value, is_known_type
from .registry import (
    CommandNotFound,
    all_commands,
    get_command,
    is_registered,
    register,
)
from .repository import MetadataRepository
from .status import Status
from .storage import StorageLocator

__all__ = [
    "ActionBuffer",
    "ActionLoadError",
    "ActionQuery",
    "ActionSchemaError",
    "CommandBase",
    "CommandBuffer",
    "CommandNotFound",
    "MetadataRepository",
    "OutputRef",
    "ParameterBuffer",
    "ParameterCastError",
    "Status",
    "StepBuffer",
    "StorageLocator",
    "all_commands",
    "build_action_buffer",
    "cast_value",
    "diff_dicts",
    "get_command",
    "is_known_type",
    "is_registered",
    "load_action",
    "register",
]
