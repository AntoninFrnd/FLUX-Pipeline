# Providers: implementations of the flux_contracts interfaces.
#
# The contracts live in the standalone brick <repo>/bricks/flux_contracts. In dev that
# folder is not installed, so it is put on sys.path here; the frozen sidecar gets it
# from the pathex of packaging/backend.spec.

from __future__ import annotations

import sys
from pathlib import Path

_CONTRACTS = Path(__file__).resolve().parents[2] / "bricks" / "flux_contracts"

try:
    import flux_contracts  # pyright: ignore[reportUnusedImport]
except ImportError:
    if _CONTRACTS.is_dir() and str(_CONTRACTS) not in sys.path:
        sys.path.insert(0, str(_CONTRACTS))
    import flux_contracts  # noqa: F401  # pyright: ignore[reportUnusedImport]
