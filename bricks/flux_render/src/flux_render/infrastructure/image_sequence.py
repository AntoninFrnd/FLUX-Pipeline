"""Find an image sequence on disk from a path the artist pastes (denoise of an already rendered sequence).

Accepted: one frame (.../SH010.1001.exr), a pattern (.../SH010.####.exr, .../SH010.$F4.exr) or a folder holding a
single sequence. Result: folder, husk-style pattern (SH010.$F4.exr), first / last frame, gaps.
"""

from __future__ import annotations

import re
from pathlib import Path

_FRAME = re.compile(r"^(?P<head>.*?)(?P<num>\d+)(?P<tail>\.exr)$", re.IGNORECASE)
_PATTERN = re.compile(r"^(?P<head>.*?)(?:(?P<hashes>#+)|\$F(?P<pad>\d))(?P<tail>\.exr)$", re.IGNORECASE)


class SequenceError(ValueError):
    """Readable French message."""


def find(path: str) -> dict[str, object]:
    """{"folder", "pattern", "first", "last", "count", "missing"}. Raises SequenceError."""
    given = Path(str(path or "").strip().strip('"'))
    if not str(given) or str(given) == ".":
        raise SequenceError("Chemin de la sequence vide")
    if given.is_dir():
        folder = given
        head, tail, pad = _single_sequence(given)
    else:
        folder = given.parent
        head, tail, pad = _named_sequence(given.name)
        if not folder.is_dir():
            raise SequenceError(f"Dossier introuvable : {folder}")
    if not 1 <= pad <= 9:
        raise SequenceError("Numero d'image de 1 a 9 chiffres attendu")

    frames = _frames(folder, head, tail, pad)
    if not frames:
        raise SequenceError(f"Aucune image {head}{'#' * pad}{tail} dans {folder}")
    present = set(frames)
    missing = [frame for frame in range(frames[0], frames[-1] + 1) if frame not in present]
    return {"folder": folder, "pattern": f"{head}$F{pad}{tail}", "first": frames[0], "last": frames[-1],
            "count": len(frames), "missing": missing}  # fmt: skip


def _single_sequence(folder: Path) -> tuple[str, str, int]:
    found: set[tuple[str, str, int]] = set()
    for file in folder.iterdir():
        match = _FRAME.match(file.name)
        if match and file.is_file():
            found.add((match["head"], match["tail"], len(match["num"])))
    if not found:
        raise SequenceError(f"Aucune image .exr numerotee dans {folder}")
    if len(found) > 1:
        names = ", ".join(sorted(f"{head}{'#' * pad}{tail}" for head, tail, pad in found))
        raise SequenceError(f"Plusieurs sequences dans {folder} ({names}) : donner le chemin d'une image")
    return found.pop()


def _named_sequence(name: str) -> tuple[str, str, int]:
    match = _PATTERN.match(name)
    if match:
        return match["head"], match["tail"], len(match["hashes"]) if match["hashes"] else int(match["pad"])
    match = _FRAME.match(name)
    if not match:
        raise SequenceError(f"Pas une image .exr numerotee : {name}")
    return match["head"], match["tail"], len(match["num"])


def _frames(folder: Path, head: str, tail: str, pad: int) -> list[int]:
    pattern = re.compile(re.escape(head) + rf"(\d{{{pad}}})" + re.escape(tail) + "$", re.IGNORECASE)
    frames: list[int] = []
    for file in folder.iterdir():
        match = pattern.match(file.name)
        if match and file.is_file():
            frames.append(int(match.group(1)))
    return sorted(frames)
