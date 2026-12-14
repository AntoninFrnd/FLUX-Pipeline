# flux_runtime — what several FLUX bricks share to run, with no business logic (ADR 0100 point 2).
#
# Standard library only and imports nothing from FLUX, like flux_naming, so any brick, provider or
# DCC-side script can use it. Python 3.10 compatible: DCC-side code runs in Maya 2024. It only grows
# by what at least two bricks use. Import the module you need: `from flux_runtime.logs import get_logger`.

from __future__ import annotations
