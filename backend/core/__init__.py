# core — shared backend services. Four of its modules now live in the brick flux_runtime (bricks step 7).
#
# The bricks are not installed in dev, and DCC-side scripts (Maya, Houdini) import core with only
# backend/ on their path: put the src folder of each brick that left backend/ on sys.path here, the one
# place every importer of core goes through. The frozen backend gets them from the pathex of
# packaging/backend.spec.

import sys
from pathlib import Path

_BRICKS = Path(__file__).resolve().parents[2] / "bricks"
_BRICKS_WITH_SRC = (
    "flux_naming",
    "flux_runtime",
    "flux_dispatcher",
    "flux_activity",
    "flux_launcher",
    "flux_production",
    "flux_review",
    "flux_calendar",
    "flux_roles",
    "flux_team",
    "flux_accounts",
    "flux_settings",
    "flux_system",
    "flux_publisher",
    "flux_importer",
    "flux_shelves",
    "flux_work",
    "flux_folders",
    "flux_render",
    "flux_notify",
    "flux_usd",
    "flux_flows",
)

for _name in _BRICKS_WITH_SRC:
    _source = _BRICKS / _name / "src"
    if _source.is_dir() and str(_source) not in sys.path:
        sys.path.insert(0, str(_source))
