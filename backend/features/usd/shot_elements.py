"""The elements that artists publish one by one in a shot: the copies of the assets of its breakdown."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from core.tokens_store import load_tokens
from flux_naming.constants import DECOR_TYPE
from flux_naming.tokens import type_of_name
from flux_usd import AssetCopy, shot_prim_of

from features.usd._shot_casting import read_casting
from features.usd._shot_lines import SEQUENCE_DECOR, element_name, find_lines, shot_tokens
from features.usd.asset_assembly import assembly_state
from features.usd.shot_assembly import shot_state


@dataclass(frozen=True)
class ShotElement:
    """One copy of an asset in a shot."""

    name: str
    """`hero01`, or `streetLamp01` for the copy `lamp01` of the decor `street`."""
    asset: str
    """`hero`."""
    prim: str
    """Where the shot holds it: `/assets/char/hero01`."""
    decor: str = ""
    """The decor that it is a part of, empty for an asset of the breakdown."""


def find_cast_elements(project: Path, sequence: str, shot: str) -> list[ShotElement]:
    """The copies that the shot can show, whose asset is assembled: those of the breakdown, then those of its decors.

    Raises ValueError when the project does not know the shot.
    """
    has_sequence_decor = SEQUENCE_DECOR in find_lines(project, shot_tokens(project, sequence, shot))
    copies = read_casting(project, sequence, shot, has_sequence_decor).copies
    elements: list[ShotElement] = []
    for copy in copies:
        if not copy.is_decor:
            asset = copy.file.parent.parent.name  # <asset>/usd/asset_<asset>.usda
            elements.append(ShotElement(copy.name, asset, shot_prim_of(copy)))
    for copy in copies:
        if copy.is_decor:
            elements.extend(_decor_elements(project, copy))
    return elements


def _decor_elements(project: Path, decor: AssetCopy) -> Iterator[ShotElement]:
    """The assets put in *decor*. Those of a decor inside it are left out: its own copies have no name in the shot."""
    state = assembly_state(project, decor.name)
    if state is None:
        return
    tokens = load_tokens(project)
    for copy in state.copies:
        asset_type = type_of_name(tokens, copy.asset)
        if asset_type != DECOR_TYPE and copy.name not in state.waiting:
            prim = f"{shot_prim_of(decor)}/{asset_type}/{copy.name}"
            yield ShotElement(element_name(prim), copy.asset, prim, decor.name)


def find_shown_version(project: Path, sequence: str, shot: str, step: str, element: str) -> str:
    """What the shot shows of *step* for *element*, `anim/polish/main/hero01 v003`; empty when it shows nothing."""
    state = shot_state(project, sequence, shot)
    versions = state.versions if state else {}
    for line, version in versions.items():
        if line.startswith(f"{step}/") and line.endswith(f"/{element}"):
            return f"{line} {version}"
    return ""
