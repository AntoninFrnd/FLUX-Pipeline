# core — shared backend services. Four of its modules now live in the brick flux_runtime (bricks step 7).
#
# The bricks are not installed in dev, and DCC-side scripts (Maya, Houdini) import core with only
# backend/ on their path: put bricks/flux_runtime/src on sys.path here, the one place every importer
# of core goes through. The frozen backend gets it from the pathex of scripts/backend.spec.

import sys
from pathlib import Path

_FLUX_RUNTIME_SRC = Path(__file__).resolve().parents[2] / "bricks" / "flux_runtime" / "src"

if _FLUX_RUNTIME_SRC.is_dir() and str(_FLUX_RUNTIME_SRC) not in sys.path:
    sys.path.insert(0, str(_FLUX_RUNTIME_SRC))
