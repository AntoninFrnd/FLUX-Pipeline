"""The elements that artists publish one by one in a shot: the copies of the assets of its breakdown."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flux_usd import shot_prim_of

from features.usd._shot_casting import read_casting
from features.usd._shot_lines import SEQUENCE_DECOR, find_lines, shot_tokens
from features.usd.shot_assembly import shot_state


@dataclass(frozen=True)
class ShotElement:
    """One copy of an asset in a shot."""

    name: str
    """`hero01`."""
    asset: str
    """`hero`."""
    prim: str
    """Where the shot holds it: `/assets/char/hero01`."""


def find_cast_elements(project: Path, sequence: str, shot: str) -> list[ShotElement]:
    """The copies that the shot can show, whose asset is assembled. Decors are dressed, they are not in the list.

    Raises ValueError when the project does not know the shot.
    """
    has_sequence_decor = SEQUENCE_DECOR in find_lines(project, shot_tokens(project, sequence, shot))
    elements: list[ShotElement] = []
    for copy in read_casting(project, sequence, shot, has_sequence_decor).copies:
        if not copy.is_decor:
            asset = copy.file.parent.parent.name  # <asset>/usd/asset_<asset>.usda
            elements.append(ShotElement(copy.name, asset, shot_prim_of(copy)))
    return elements


def find_shown_version(project: Path, sequence: str, shot: str, step: str, element: str) -> str:
    """What the shot shows of *step* for *element*, `anim/polish/main/hero01 v003`; empty when it shows nothing."""
    state = shot_state(project, sequence, shot)
    versions = state.versions if state else {}
    for line, version in versions.items():
        if line.startswith(f"{step}/") and line.endswith(f"/{element}"):
            return f"{line} {version}"
    return ""
