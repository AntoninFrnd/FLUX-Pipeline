"""What a render job will read: the full dependency closure of a USD file (pxr UsdUtils)."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

# {"layers": [...], "last_pointers": [...], "unresolved": [...]}
Audit = dict[str, list[str]]


class _Layer(Protocol):
    realPath: str  # noqa: N815  pxr's Sdf.Layer attribute name
    identifier: str


# UsdUtils.ComputeAllDependencies: (layers, assets, unresolved paths).
_Compute = Callable[[str], tuple[list[_Layer], object, list[str]]]


def audit_dependencies(usd_path: Path, is_last_pointer: Callable[[Path], bool]) -> Audit:
    """Every layer the file reads, the LAST pointers among them and the paths that do not resolve."""
    # pxr ships no type stubs and is heavy: loaded by name, only when a submit audits its USD.
    compute = cast("_Compute", importlib.import_module("pxr.UsdUtils").ComputeAllDependencies)
    layers, _assets, unresolved = compute(str(usd_path))
    paths: list[str] = []
    for layer in layers:
        paths.append(layer.realPath or layer.identifier)

    last_pointers: list[str] = []
    for path in paths:
        if is_last_pointer(Path(path)):
            last_pointers.append(path)
    return {
        "layers": paths,
        "last_pointers": last_pointers,
        "unresolved": [str(path) for path in unresolved],
    }
