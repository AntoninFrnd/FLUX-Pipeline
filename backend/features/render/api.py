"""Public door of render: the only module other code imports from features.render.

Render builds farm jobs (Tractor through its bridge), freezes a shot or a USD file before a
render so LAST can move on, and holds the per-team render settings. The dispatcher calls it to
send and follow jobs. tcl_word, tcl_command and tractor_number wrap private helpers of the job
builder and the bridge, so the Tractor syntax keeps one implementation.
"""

from __future__ import annotations

from features.render import job_builder, tractor_bridge
from features.render.farm_paths import to_farm_path
from features.render.freeze import freeze_shot, freeze_usd, next_render_dir, shot_render_folder, usd_render_folder
from features.render.job_builder import (
    RENDERER_DELEGATES,
    JobValidationError,
    after_clause,
    chunk_frames,
    is_drive_letter_path,
)
from features.render.team_settings import effective_settings as effective_render_settings
from features.render.tractor_bridge import BridgeError as TractorBridgeError
from features.render.tractor_bridge import call as call_tractor_bridge
from features.render.tractor_bridge import job_state as tractor_job_state
from features.render.tractor_bridge import kill as kill_tractor_job

__all__ = [
    "RENDERER_DELEGATES",
    "JobValidationError",
    "TractorBridgeError",
    "after_clause",
    "call_tractor_bridge",
    "chunk_frames",
    "effective_render_settings",
    "freeze_shot",
    "freeze_usd",
    "is_drive_letter_path",
    "kill_tractor_job",
    "next_render_dir",
    "shot_render_folder",
    "tcl_command",
    "tcl_word",
    "to_farm_path",
    "tractor_job_state",
    "tractor_number",
    "usd_render_folder",
]


def tcl_word(value: str) -> str:
    """*value* braced as one Tcl word, the way Tractor job scripts quote titles and paths."""
    return job_builder._tcl(value)  # pyright: ignore[reportPrivateUsage]


def tcl_command(argv: list[str]) -> str:
    """*argv* as one braced Tcl command list, each argument with spaces braced on its own."""
    return job_builder._tcl_cmd(argv)  # pyright: ignore[reportPrivateUsage]


def tractor_number(value: object) -> int:
    """A Tractor counter as an int, 0 when the bridge sent nothing or something unreadable."""
    return tractor_bridge._int(value)  # pyright: ignore[reportPrivateUsage]
