"""The "Copy Path Relative" of the Folder Manager.

Turns a project path into a Houdini path built on the scene variables set by the FLUX Work HDA:
``$FLUX/DOSSIER_PROJETS/$PROD/shots/$SEQ/$SHOT/fx/...`` (the project layout).

* $PROD  = the project folder.
* $SEQ   = the sequence segment under shots/ (after the optional episode), $SHOT = the next one when it is a shot of
  that sequence.
* $ASSET = the folder of a character (assets/char/<name>), the only kind of asset a Work points at.

A whole segment becomes ``$VAR``; the same value inside a later segment (a file name like ``seq010_sh020_fx_...``)
becomes ``${VAR}``, only on ``_ . -`` boundaries.
"""

from __future__ import annotations

import re
from typing import cast

from flux_naming.constants import ASSETS_DIR, SHOTS_DIR
from flux_naming.tokens import TokensDocument, shot_key

CHAR_TYPE = "char"
ROOT = "$FLUX/DOSSIER_PROJETS"


def relative_path(tokens: TokensDocument, project: str, rel_path: str) -> str:
    """Houdini path of *rel_path* (relative to the project root) with $PROD/$SEQ/$SHOT/$ASSET."""
    parts = _split(rel_path)
    seq_index, shot_index = _seq_shot(tokens, parts)
    variable_at = {seq_index: "SEQ", shot_index: "SHOT", _asset(parts): "ASSET"}

    found: list[tuple[str, str]] = [("PROD", project)]  # (variable, value) seen so far
    out: list[str] = []
    for index, part in enumerate(parts):
        variable = variable_at.get(index)
        if variable:
            out.append("$" + variable)
            found.append((variable, part))
            continue

        replaced = part
        for name, value in found:
            # Boundaries keep "seq01" from matching inside "seq010".
            pattern = rf"(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])"
            replaced = re.sub(pattern, "${%s}" % name, replaced, flags=re.IGNORECASE)  # noqa: UP031  braces stay literal
        out.append(replaced)
    return "/".join([ROOT, "$PROD", *out])


def _split(path: str) -> list[str]:
    return [part for part in path.replace("\\", "/").split("/") if part]


def _seq_shot(tokens: TokensDocument, parts: list[str]) -> tuple[int, int]:
    """Index of the sequence segment and of its shot segment (-1 when absent)."""
    if not parts or parts[0].lower() != SHOTS_DIR:
        return -1, -1
    seqs = _lowered_keys(tokens.get("seq"))
    shots = _lowered_keys(tokens.get("shot"))

    for index in (1, 2):  # shots/<seq> or shots/<ep>/<seq>
        if index < len(parts) and parts[index].lower() in seqs:
            following = parts[index + 1].lower() if index + 1 < len(parts) else ""
            is_shot = bool(following) and shot_key(parts[index].lower(), following) in shots
            return index, (index + 1 if is_shot else -1)
    return -1, -1


def _lowered_keys(table: object) -> set[str]:
    """The keys of a tokens table (seq or shot), in lower case."""
    keys: set[str] = set()
    for key in cast("dict[str, object]", table or {}):
        keys.add(str(key).lower())
    return keys


def _asset(parts: list[str]) -> int:
    """Index of the character folder segment (-1 when the path is not under one)."""
    if len(parts) > 2 and parts[0].lower() == ASSETS_DIR and parts[1].lower() == CHAR_TYPE:
        return 2
    return -1
