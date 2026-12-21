"""Public door of render: the only module other code imports from features.render.

The engine is the flux_render brick (bricks/flux_render): Tractor job scripts and the external bridge, farm targeting
and Shares, team settings over the studio environment, exit codes, freeze of LAST before a submit. This door plugs into
it what only the FLUX backend knows: where a project keeps render.json (core.paths), which environment file the studio
links to (core.studio_config), the LAST pointer reader (core.publish_store), the shot stage writer (features.usd) and
the shot render folder (core.tokens_store + flux_naming).

Paths and the environment are read at each call, so a test that patches core.paths or environment_file is followed.
The brick modules are re-exported for the router; the function names are the ones callers used before the brick.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import cast

from core import paths, studio_config
from core.publish_store import last_pointer
from flux_render.core import farm_targets, job_spec, limits_config, team_rules
from flux_render.core.job_spec import (
    DENOISE_DIR,
    RENDERER_DELEGATES,
    JobValidationError,
    RenderJobSpec,
    after_clause,
    chunk_frames,
    is_drive_letter_path,
    tcl_command,
    tcl_word,
)
from flux_render.core.studio_env import DEFAULTS as STUDIO_ENV_DEFAULTS
from flux_render.core.studio_env import FARM_DEFAULTS, StudioEnvError
from flux_render.infrastructure import engine_config, farm_paths, image_sequence, tractor_bridge
from flux_render.infrastructure.tractor_bridge import BridgeError as TractorBridgeError
from flux_render.infrastructure.tractor_bridge import call as call_tractor_bridge
from flux_render.infrastructure.tractor_bridge import job_state as tractor_job_state
from flux_render.infrastructure.tractor_bridge import kill as kill_tractor_job
from flux_render.infrastructure.tractor_bridge import number as tractor_number
from flux_render.services import exit_code_log, render_settings
from flux_render.services import freeze as brick_freeze
from flux_render.services.freeze import copy_freeze_script, next_render_dir, reserve_render_dir, usd_render_folder

__all__ = [
    "DENOISE_DIR",
    "FARM_DEFAULTS",
    "RENDERER_DELEGATES",
    "STUDIO_ENV_DEFAULTS",
    "JobValidationError",
    "RenderJobSpec",
    "StudioEnvError",
    "TractorBridgeError",
    "after_clause",
    "call_tractor_bridge",
    "chunk_frames",
    "copy_freeze_script",
    "effective_render_settings",
    "engine_config",
    "environment_file",
    "exit_code_log",
    "exit_codes_path",
    "farm_paths",
    "farm_targets",
    "freeze_shot",
    "freeze_usd",
    "image_sequence",
    "is_drive_letter_path",
    "job_spec",
    "kill_tractor_job",
    "limits_config",
    "live_shot",
    "next_render_dir",
    "read_environment",
    "render_json_path",
    "reserve_render_dir",
    "shot_render_folder",
    "tcl_command",
    "tcl_word",
    "team_rules",
    "to_farm_path",
    "tractor_bridge",
    "tractor_job_state",
    "tractor_number",
    "usd_render_folder",
    "write_environment",
    "write_render_settings",
]

RENDER_STEP = brick_freeze.RENDER_STEP


# ── Where FLUX keeps the render files ─────────────────────────────────────────


def render_json_path(project_name: str) -> Path:
    """The project's render.json (team settings), beside project.json."""
    return Path(paths.get_project_render_path(project_name))


def exit_codes_path(project_name: str) -> Path:
    """The project's exit codes store, beside render.json."""
    return render_json_path(project_name).with_name(exit_code_log.STORE_NAME)


def environment_file() -> Path | None:
    """The studio environment file CONFIG/studio.json links to, None when there is no link (or no FLUX_ROOT)."""
    try:
        return studio_config.environment_path()  # pyright: ignore[reportUnknownMemberType]
    except RuntimeError:
        return None


def to_farm_path(path: str | Path) -> str | None:
    """UNC path with forward slashes, or None when the path is on a local disk."""
    return farm_paths.to_farm_path(path)


# ── Settings: render.json over the studio environment ──────────────────────────


def read_environment(path: Path | None = None) -> dict[str, object]:
    """The studio environment (the linked file by default). Never raises."""
    return render_settings.read_environment(path if path is not None else environment_file())


def write_environment(patch: object, path: Path | None = None) -> dict[str, object]:
    """Validate and merge *patch* into the linked environment file. Raises StudioEnvError."""
    return render_settings.write_environment(patch, path if path is not None else environment_file())


def effective_render_settings(project_name: str, path: str | Path | None = None) -> dict[str, object]:
    """Settings the render code uses for *project_name*: render.json > studio environment > empty."""
    target = Path(path) if path is not None else render_json_path(project_name)
    return render_settings.effective_settings(target, project_name, _env_farm(), os.environ.get("TRACTOR_ENGINE", ""))


def _env_farm() -> dict[str, object]:
    """The farm section of the studio environment ({} when it is missing)."""
    farm = read_environment().get("farm")
    return cast("dict[str, object]", farm) if isinstance(farm, dict) else {}


def write_render_settings(project_name: str, patch: object) -> dict[str, object]:
    """Validate and merge *patch* into the project's render.json. Raises ValueError."""
    return render_settings.write_settings(render_json_path(project_name), patch, _env_farm())


# ── Freeze before a submit ─────────────────────────────────────────────────────


class _UsdStages:
    """The shot stages of features.usd, imported at call time (pxr and the USD assembler are heavy)."""

    def write_stage(self, project_path: Path, seq: str, shot: str, *, user: str, frozen: bool) -> dict[str, object]:
        from features.usd import api as usd_api  # noqa: PLC0415  heavy (pxr), only loaded by a submit

        return usd_api.write_stage(project_path, seq, shot, user=user, frozen=frozen)

    def shot_last_file(self, project_path: Path, seq: str, shot: str) -> Path:
        from features.usd import api as usd_api  # noqa: PLC0415  heavy (pxr), only loaded by a submit

        return Path(usd_api.shot_last_file(project_path, seq, shot))


def _last_target(path: Path) -> str | None:
    flux = cast("dict[str, object] | None", last_pointer.read_layer_flux(path))  # pyright: ignore[reportUnknownMemberType]
    target = (flux or {}).get("target")
    return str(target) if target else None


def freeze_usd(usd_path: Path, *, freeze: bool = True) -> dict[str, object]:
    """Pick the vNNN behind a LAST pointer, then audit what the job will read."""
    return brick_freeze.freeze_usd(usd_path, _last_target, freeze=freeze)


def freeze_shot(project_path: Path, seq: str, shot: str, *, user: str = "", freeze: bool = True) -> dict[str, object]:
    """Shot stage to render: a frozen stage version (default) or the current LAST."""
    return brick_freeze.freeze_shot(_UsdStages(), project_path, seq, shot, user=user, freeze=freeze)


def live_shot(project_path: Path, seq: str, shot: str, *, user: str = "") -> dict[str, object]:
    """Shot stage still reading LAST, regenerated now (a scheduled job freezes it on the blade)."""
    return brick_freeze.live_shot(_UsdStages(), project_path, seq, shot, user=user)


def shot_render_folder(project_path: Path, seq: str, shot: str) -> Path:
    """shots/[ep/]seq/shot/render/{render task}/main: the folder of the shot's render vNNN/ (ADR 0097 step layout),
    so a step / task scan of the shot never sees a render version as a task."""
    from core.tokens_store import load_tokens  # noqa: PLC0415  project tokens, only when a shot is rendered
    from flux_naming import layout  # noqa: PLC0415  naming brick, only when a shot is rendered
    from flux_naming.tokens import default_task, ep_of_seq  # noqa: PLC0415  same

    tokens = load_tokens(Path(project_path)) or {}
    return layout.variant_dir(project_path, {
        "seq": seq, "shot": shot, "ep": ep_of_seq(tokens, seq),
        "step": RENDER_STEP, "task": default_task(tokens, RENDER_STEP, is_shot=True),
    })  # fmt: skip
