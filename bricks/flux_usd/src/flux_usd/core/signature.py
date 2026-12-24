"""The signature of a published geometry or rig: enough to know, without reading its points, what still fits it.

A rig stores one weight per point, in the order of the points. A model with as many points in another order looks right
to every count and scrambles the character: only a comparison with the model the rig was made on can tell.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

# customLayerData of a published file: {"flux": {"signature": {"topology": {place: names}, ...}}}
LAYER_DATA = "flux"
SIGNATURE = "signature"

Names = Mapping[str, tuple[str, ...]]
"""What each place holds. A place is a prim path, then the variants it is written in: `/hero/geo/body{model=clean}`."""


@dataclass(frozen=True)
class Signature:
    """What the other departments rely on in one file."""

    topology: Names
    """One hash per part: its faces or curves, and its number of points. Moving points does not change it."""
    uv_sets: Names
    joints: Names
    """The joints of each skeleton, by full path: that is how USD matches an animation with them."""


def lost_names(before: Names, now: Names) -> dict[str, list[str]]:
    """The places of *before* that no longer hold all their names, with the names they lost.

    A place that is gone is left out, and so is a new one: a removed part has its own check, and a new variant
    breaks nothing.
    """
    by_place: dict[str, list[set[str]]] = {}
    for place, names in now.items():
        for outer in _enclosing(place):
            by_place.setdefault(outer, []).append(set(names))

    lost: dict[str, list[str]] = {}
    for place, names in before.items():
        # A part may now sit in new variants (LODs added later): it is intact when one of them still has it.
        candidates = [set(now[place])] if place in now else by_place.get(place, [])
        missing = [set(names) - candidate for candidate in candidates]
        if missing and all(missing):
            lost[place] = sorted(min(missing, key=len))
    return lost


def prim_of(place: str) -> str:
    """The prim path of *place*, without its variants."""
    return place.partition("{")[0]


def _enclosing(place: str) -> Iterator[str]:
    """*place*, then the same prim outside each of its variants, the innermost first."""
    yield place
    while "{" in place:
        place = place.rpartition("{")[0]
        yield place
