"""Edit a decor from FLUX: create it, change its copies of assets, publish where a scene has placed them.

FLUX decides what is in the decor, the software where it is: a set dressing holds one matrix per copy and nothing else,
so Maya and Houdini share one writer.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from core.publish_store import live_pointer, publish_layout
from core.publish_store.modif_log import append_log
from core.tokens_store import add_token, load_tokens
from flux_naming.constants import DECOR_TYPE
from flux_naming.naming import format_version, validate_token
from flux_naming.tokens import type_of_name
from flux_usd import BuildReport
from pxr import Gf, Sdf, Usd, Vt

from features.folder_manager import api as folder_manager
from features.usd.asset_assembly import (
    DecorCopy,
    assemble_assembly,
    assembly_state,
    dressing_line,
    set_assembly_copies,
)
from features.usd.component_file import asset_tokens, find_component

_EXTENSION = ".usda"
_PRIM_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_MOST_COPIES_AT_ONCE = 500

_Copies = list[DecorCopy]


@dataclass(frozen=True)
class Edit:
    """What an edit of a decor has given."""

    report: BuildReport
    """No file: nothing was changed."""
    warnings: list[str]
    version: str = ""
    """The version of the set dressing, when it is what was published."""


def create_decor(project: Path, name: str, source: str = "") -> Edit:
    """Make the decor *name*, empty or with the copies of the decor *source*, and assemble it.

    Raises ValueError for a wrong or taken name, UsdFileError when a file cannot be written.
    """
    problem = validate_token(name)
    if problem:
        raise ValueError(f"nom de decor invalide : {name!r} ({problem})")
    asset_type = type_of_name(load_tokens(project), name)
    if asset_type not in (None, DECOR_TYPE):
        raise ValueError(f"{name} est deja un asset de type {asset_type} : choisis un autre nom pour le decor")
    if asset_type and assembly_state(project, name) is not None:
        raise ValueError(f"le decor {name} existe deja")
    copies = _copies_of(project, source) if source else []

    if asset_type is None:
        if DECOR_TYPE not in load_tokens(project)["type"]:
            add_token(project, "type", DECOR_TYPE)
        folder_manager.create_asset(project, DECOR_TYPE, name)
    return Edit(set_assembly_copies(project, name, copies), [])


def edit_decor(project: Path, name: str, operations: Sequence[Mapping[str, Any]]) -> Edit:
    """Apply *operations* to the copies of the decor, then assemble it. Raises ValueError when one makes no sense.

    Each is `{"op": ...}` with: `add` asset, count · `remove` name · `duplicate` name · `rename` name, new_name ·
    `relink` name, asset · `set_choice` name, set, choice (an empty choice goes back to that of the asset).
    """
    before = _copies_of(project, name)
    copies = list(before)
    warnings: list[str] = []
    for operation in operations:
        apply = _OPERATIONS.get(str(operation.get("op")))
        if apply is None:
            raise ValueError(f"operation inconnue : {operation.get('op')!r}")
        warnings += apply(project, copies, operation)
    if copies == before:
        return Edit(BuildReport([], []), warnings)
    return Edit(set_assembly_copies(project, name, copies), warnings)


def asset_choices(project: Path, asset: str) -> dict[str, list[str]]:
    """The variants that *asset* offers, by variant set."""
    file = find_component(project, asset)
    if file is None:
        return {}
    stage = Usd.Stage.Open(str(file), Usd.Stage.LoadNone)  # Its prims die with it.
    sets = stage.GetDefaultPrim().GetVariantSets()
    choices: dict[str, list[str]] = {}
    for name in sets.GetNames():
        choices[name] = sets.GetVariantSet(name).GetVariantNames()
    return choices


def publish_dressing(
    project: Path, name: str, placements: Mapping[str, Sequence[float]], *, user: str = "", source: str = ""
) -> Edit:
    """Publish where the copies of the decor are, then assemble it.

    *placements* gives a local matrix of 16 values by the path of a copy in the scene, whose last name counts. Raises
    ValueError when the scene holds no copy of the decor, UsdFileError when the decor cannot be written.
    """
    rows, warnings = _match(_copies_of(project, name), placements)
    if not rows:
        raise ValueError(f"aucune copie du decor {name} trouvee dans la scene")

    line = dressing_line(project, name)
    number = publish_layout.reserve_version(line.folder, line.base, _EXTENSION)
    file = publish_layout.flat_version_path(line.folder, line.base, number, _EXTENSION)
    try:
        _write_dressing(project, name, rows, file)
    except Exception:
        publish_layout.discard_rendered_version(line.folder, line.base, _EXTENSION, number)
        raise
    live = live_pointer.write_live(line.folder, line.base, _EXTENSION, file, number, live_pointer.MODE_LAYER, user=user)
    if live is None:
        warnings.append(
            publish_layout.last_problem(line.folder, line.base, _EXTENSION, number)
            or "le live du decor est bloque sur une autre version : le decor ne montre pas ce placement"
        )
    version = format_version(number)
    append_log(line.folder, line.base, version, f"placement publie depuis {source or 'FLUX'}", user or "flux")
    return Edit(assemble_assembly(project, name), warnings, version)


# ── Operations ─────────────────────────────────────────────────────────────────


def _copies_of(project: Path, name: str) -> _Copies:
    state = assembly_state(project, name)
    if state is None:
        raise ValueError(f"decor introuvable : {name}")
    return list(state.copies)


def _find(copies: _Copies, name: object) -> int:
    for index, copy in enumerate(copies):
        if copy.name == name:
            return index
    raise ValueError(f"copie introuvable : {name}")


def _next_name(copies: _Copies, asset: str) -> str:
    taken = {copy.name for copy in copies}
    number = 1
    while f"{asset}{number:02d}" in taken:
        number += 1
    return f"{asset}{number:02d}"


def _known_asset(project: Path, operation: Mapping[str, Any]) -> str:
    return asset_tokens(project, str(operation.get("asset") or ""))["name"]


def _add(project: Path, copies: _Copies, operation: Mapping[str, Any]) -> list[str]:
    asset = _known_asset(project, operation)
    for _ in range(max(1, min(int(operation.get("count") or 1), _MOST_COPIES_AT_ONCE))):
        copies.append(DecorCopy(_next_name(copies, asset), asset))
    return []


def _remove(_project: Path, copies: _Copies, operation: Mapping[str, Any]) -> list[str]:
    del copies[_find(copies, operation.get("name"))]
    return []


def _duplicate(_project: Path, copies: _Copies, operation: Mapping[str, Any]) -> list[str]:
    copy = copies[_find(copies, operation.get("name"))]
    copies.append(replace(copy, name=_next_name(copies, copy.asset)))
    return []


def _rename(_project: Path, copies: _Copies, operation: Mapping[str, Any]) -> list[str]:
    index = _find(copies, operation.get("name"))
    name = str(operation.get("new_name") or "")
    if not _PRIM_NAME.fullmatch(name):
        raise ValueError(f"nom de copie invalide : {name!r}")
    if any(copy.name == name for copy in copies):
        raise ValueError(f"copie deja existante : {name}")
    old = copies[index].name
    copies[index] = replace(copies[index], name=name)
    return [f"{old} renomme en {name} : son placement publie vise encore l'ancien nom, republier le placement"]


def _relink(project: Path, copies: _Copies, operation: Mapping[str, Any]) -> list[str]:
    index = _find(copies, operation.get("name"))
    asset = _known_asset(project, operation)
    offered = asset_choices(project, asset)
    kept: dict[str, str] = {}
    warnings: list[str] = []
    for variant_set, choice in copies[index].variants.items():
        if choice in offered.get(variant_set, []):
            kept[variant_set] = choice
        else:
            warnings.append(f"{copies[index].name} : choix {variant_set} perdu, {asset} ne l'a pas")
    copies[index] = replace(copies[index], asset=asset, variants=kept)
    return warnings


def _set_choice(project: Path, copies: _Copies, operation: Mapping[str, Any]) -> list[str]:
    index = _find(copies, operation.get("name"))
    copy = copies[index]
    variant_set, choice = str(operation.get("set") or ""), str(operation.get("choice") or "")
    offered = asset_choices(project, copy.asset).get(variant_set, [])
    if choice and choice not in offered:
        raise ValueError(
            f"{copy.asset} : choix {choice!r} inconnu pour {variant_set} ({', '.join(offered) or 'aucun'})"
        )
    variants = {name: value for name, value in copy.variants.items() if name != variant_set}
    if choice:
        variants[variant_set] = choice
    copies[index] = replace(copy, variants=variants)
    return []


_OPERATIONS: dict[str, Callable[[Path, _Copies, Mapping[str, Any]], list[str]]] = {
    "add": _add,
    "remove": _remove,
    "duplicate": _duplicate,
    "rename": _rename,
    "relink": _relink,
    "set_choice": _set_choice,
}


# ── Set dressing ───────────────────────────────────────────────────────────────


def _match(
    copies: _Copies, placements: Mapping[str, Sequence[float]]
) -> tuple[list[tuple[DecorCopy, Sequence[float]]], list[str]]:
    """The matrix of each copy found in the scene, and what does not fit."""
    waited = {copy.name: copy for copy in copies}
    rows: list[tuple[DecorCopy, Sequence[float]]] = []
    warnings: list[str] = []
    for path, matrix in placements.items():
        # `/street/props/lamp01`, `|street|props|lamp01` or `street:lamp01`.
        copy = waited.pop(re.split(r"[/|:]", path)[-1], None)
        if copy is None:
            warnings.append(f"pas une copie du decor, ou deja placee, ignoree : {path}")
            continue
        if len(matrix) != 16:
            raise ValueError(f"matrice invalide pour {path} ({len(matrix)} valeurs au lieu de 16)")
        rows.append((copy, matrix))
    if waited:
        warnings.append(f"sans placement dans la scene, restent a l'origine : {', '.join(waited)}")
    return rows, warnings


def _write_dressing(project: Path, name: str, rows: list[tuple[DecorCopy, Sequence[float]]], file: Path) -> None:
    layer = Sdf.Layer.CreateNew(str(file))
    layer.defaultPrim = name
    for copy, matrix in rows:
        asset_type = asset_tokens(project, copy.asset)["type"]
        prim = Sdf.CreatePrimInLayer(layer, f"/{name}/{asset_type}/{copy.name}")
        transform = Sdf.AttributeSpec(prim, "xformOp:transform", Sdf.ValueTypeNames.Matrix4d)
        transform.default = Gf.Matrix4d(*map(float, matrix))
        order = Sdf.AttributeSpec(prim, "xformOpOrder", Sdf.ValueTypeNames.TokenArray, Sdf.VariabilityUniform)
        order.default = Vt.TokenArray(["xformOp:transform"])
    layer.Save()
