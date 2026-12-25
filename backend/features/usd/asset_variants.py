"""The variants that an asset offers, and how somebody retires one without a new publish.

A retired variant stays in the published files: a shot that already picked it still loads it, the others
no longer see it.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from flux_usd import BuildReport
from flux_usd.core.departments import RETIRED_VARIANTS
from pxr import Usd

from features.usd.asset_component import component_state, set_retired_variants
from features.usd.component_file import find_component


@dataclass(frozen=True)
class AssetVariant:
    set: str
    name: str
    is_default: bool
    retired: Literal["", "flux", "department"]
    """Who retired it. Only the department itself takes back what it marked in its publish."""


def list_variants(project: Path, asset: str) -> list[AssetVariant]:
    """Every variant of *asset*, the retired ones included; none when it is not assembled yet.

    Raises ValueError when the project does not know the asset.
    """
    file = find_component(project, asset)
    if file is None:
        return []

    # Loaded: the default is the choice of a department, which the first file does not repeat.
    stage = Usd.Stage.Open(str(file))
    prim = stage.GetDefaultPrim()
    marks = prim.GetCustomDataByKey(RETIRED_VARIANTS) or {}
    retired_here = _retired_here(project, asset)

    offered = _offered(file)
    variants: list[AssetVariant] = []
    for set_name in sorted(offered):
        default = prim.GetVariantSet(set_name).GetVariantSelection()
        for name in offered[set_name]:
            variants.append(AssetVariant(set_name, name, name == default, ""))
        for name in marks.get(set_name, ()):
            who = "flux" if name in retired_here.get(set_name, ()) else "department"
            variants.append(AssetVariant(set_name, name, name == default, who))
    return variants


def retire_variant(project: Path, asset: str, set_name: str, name: str) -> BuildReport:
    """Stop offering a variant of *asset*. Raises ValueError when it cannot be, UsdFileError when it is not written."""
    variant = _find(project, asset, set_name, name)
    if variant.retired:
        raise ValueError(f"{set_name}={name} est déjà retirée")
    if variant.is_default:
        raise ValueError(f"{set_name}={name} est la variante par défaut : publie d'abord un autre choix par défaut")

    retired = _retired_here(project, asset)
    retired[set_name] = sorted({*retired.get(set_name, []), name})
    return set_retired_variants(project, asset, retired)


def restore_variant(project: Path, asset: str, set_name: str, name: str) -> BuildReport:
    """Offer again a variant retired by `retire_variant`. Raises like it."""
    if _find(project, asset, set_name, name).retired != "flux":
        raise ValueError(f"{set_name}={name} n'a pas été retirée dans FLUX : son département la remet en publiant")

    retired = _retired_here(project, asset)
    retired[set_name].remove(name)
    if not retired[set_name]:
        del retired[set_name]
    return set_retired_variants(project, asset, retired)


def _offered(file: Path) -> dict[str, list[str]]:
    """The names in the first file alone: once loaded, USD lists the retired ones again."""
    stage = Usd.Stage.Open(str(file), Usd.Stage.LoadNone)  # Its prims die with it.
    sets = stage.GetDefaultPrim().GetVariantSets()
    offered: dict[str, list[str]] = {}
    for set_name in sets.GetNames():
        offered[set_name] = sets.GetVariantSet(set_name).GetVariantNames()
    return offered


def _find(project: Path, asset: str, set_name: str, name: str) -> AssetVariant:
    for variant in list_variants(project, asset):
        if (variant.set, variant.name) == (set_name, name):
            return variant
    raise ValueError(f"l'asset {asset} n'a pas de variante {set_name}={name}")


def _retired_here(project: Path, asset: str) -> dict[str, list[str]]:
    state = component_state(project, asset)
    return dict(state.retired) if state else {}
