"""The variants of an asset, read from every department at once."""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Generator, Iterable
from contextlib import contextmanager

from pxr import Sdf, Usd

from flux_usd.core.departments import RETIRED_VARIANTS

Selection = dict[str, str]
"""The variant picked in each set; a set left out keeps the default of the asset."""


def variant_selections(stage: Usd.Stage, asset: Sdf.Path) -> list[Selection]:
    """Every selection of the prim *asset* that shows something different, the default one first.

    Sets nested in one another are combined (the LODs of each model). Independent sets are not: two of them never
    write the same thing, and all their combinations would be too many.
    """
    selections: list[Selection] = [{}]
    for layer in stage.GetLayerStack(includeSessionLayers=False):
        prim = layer.GetPrimAtPath(asset)
        for selection in _nested_selections(prim) if prim else []:
            if selection not in selections:
                selections.append(selection)
    return selections


def variant_menus(selections: list[Selection]) -> dict[str, list[str]]:
    """The names each set offers, as the user of the asset sees them: a nested set is a set like the others."""
    menus: dict[str, list[str]] = {}
    for selection in selections:
        for set_name, variant in selection.items():
            names = menus.setdefault(set_name, [])
            if variant not in names:
                names.append(variant)
    return menus


def retired_variants(stages: Iterable[Usd.Stage], asset: Sdf.Path) -> dict[str, set[str]]:
    """The names each set only keeps for the shots that already use them, as marked by the last stage with the set.

    Another department repeats a set to write in it, with the marks of the day it was exported: they do not count.
    """
    retired: dict[str, set[str]] = {}
    for stage in stages:
        marks = stage.GetPrimAtPath(asset).GetCustomDataByKey(RETIRED_VARIANTS) or {}
        for set_name in variant_menus(variant_selections(stage, asset)):
            retired[set_name] = set(marks.get(set_name, ()))
    return retired


def is_retired(selection: Selection, retired: dict[str, set[str]]) -> bool:
    """True when *selection* picks a retired variant."""
    return any(variant in retired.get(set_name, ()) for set_name, variant in selection.items())


@contextmanager
def selected(stage: Usd.Stage, selection: Selection) -> Generator[None]:
    """Show *selection* on the default prim for the time of a `with`; no layer of the asset is edited."""
    session = stage.GetSessionLayer()
    Sdf.CreatePrimInLayer(session, stage.GetDefaultPrim().GetPath()).variantSelections.update(selection)
    try:
        yield
    finally:
        session.Clear()


def _nested_selections(prim: Sdf.PrimSpec) -> list[Selection]:
    selections: list[Selection] = []
    for set_name, variant_set in prim.variantSets.items():
        for name, variant in variant_set.variants.items():
            for inner in _nested_selections(variant.primSpec) or [{}]:
                selections.append({set_name: name, **inner})
    return selections
