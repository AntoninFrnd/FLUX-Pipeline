"""Which format a DCC loads first when one publish holds several.

USD (the pipeline interchange) first, then caches and meshes; DCC-native scenes last, after any unknown format.
"""

from __future__ import annotations

IMPORT_FORMAT_ORDER = (
    ".usd",
    ".usda",
    ".usdc",
    ".usdz",
    ".abc",
    ".bgeo.sc",
    ".bgeo",
    ".geo",
    ".obj",
    ".fbx",
)

DCC_SCENE_FORMATS = frozenset({".ma", ".mb", ".hip", ".hiplc"})


def import_rank(extension: str) -> int:
    """Lower is preferred: the place of *extension* in IMPORT_FORMAT_ORDER, unknown after, DCC scenes last."""
    extension = extension.lower()
    if extension in IMPORT_FORMAT_ORDER:
        return IMPORT_FORMAT_ORDER.index(extension)
    if extension in DCC_SCENE_FORMATS:
        return len(IMPORT_FORMAT_ORDER) + 1
    return len(IMPORT_FORMAT_ORDER)
