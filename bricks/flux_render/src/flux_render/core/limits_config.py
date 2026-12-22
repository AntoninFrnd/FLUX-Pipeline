"""Farm Shares in the engine's limits.config: read them, warn about the team, rewrite them (pure text work).

The studio sets the teams and their share of the farm in limits.config (Tractor Limits, "Shares" per limit tag:
nominal = fair share, cap = max part of the farm). Tractor balances the teams itself at each dispatch, nothing killed.
A job whose Tractor project is not one of the Shares falls in the default share: FLUX only warns about that.
The tag of FLUX's commands and the default share's name come from the studio environment (render_tag, default_share).

The rewrite (locked farm screen, 2026-10-23) replaces the Shares blocks only and checks, by parsing both versions,
that no other rule moved. The "Understand" phrase guards against mistakes, it is not a security.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import cast

from flux_render.core.studio_env import NEUTRAL_DEFAULT_SHARE, NEUTRAL_RENDER_TAG

# {limit tag: {team: {"nominal": float | None, "cap": float | None}}}
Shares = dict[str, dict[str, dict[str, float | None]]]
Teams = dict[str, dict[str, float]]

ENV_PHRASE = "Understand"
LIMITS_FILE = "limits.config"
_TEAM = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_COMMENT = ("#", "//")


class LimitsError(ValueError):
    """Readable French message: nothing was written."""


def parse_shares(text: str) -> Shares:
    """The Shares of every limit that has some; {} when the text is not readable."""
    try:
        data: object = json.loads(_strip_comments(text))
    except ValueError:
        return {}
    limits = cast("dict[str, object]", data).get("Limits") if isinstance(data, dict) else None
    out: Shares = {}
    for tag, spec in cast("dict[str, object]", limits).items() if isinstance(limits, dict) else ():
        shares = cast("dict[str, object]", spec).get("Shares") if isinstance(spec, dict) else None
        if not isinstance(shares, dict):
            continue
        rows = cast("dict[str, object]", shares)
        team_shares: dict[str, dict[str, float | None]] = {}
        for team, row in rows.items():
            if isinstance(row, dict):
                fields = cast("dict[str, object]", row)
                team_shares[team] = {"nominal": _number(fields.get("nominal")), "cap": _number(fields.get("cap"))}
        out[tag] = team_shares
    return out


def _strip_comments(text: str) -> str:
    # Tractor's config is JSON with '#' and '//' comment lines and the odd trailing comma.
    lines: list[str] = []
    for line in text.splitlines():
        if not line.lstrip().startswith(_COMMENT):
            lines.append(line)
    return re.sub(r",(\s*[}\]])", r"\1", "\n".join(lines))


def _number(value: object) -> float | None:
    if not isinstance(value, int | float | str):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def teams(
    shares: Shares | None, tag: str = NEUTRAL_RENDER_TAG, default_share: str = NEUTRAL_DEFAULT_SHARE
) -> list[str]:
    """Team names of the render tag (the Shares of FLUX's commands), the default share excluded."""
    return sorted(team for team in ((shares or {}).get(tag) or {}) if team != default_share)


def team_warning(
    team: str, shares: Shares | None, tag: str = NEUTRAL_RENDER_TAG, default_share: str = NEUTRAL_DEFAULT_SHARE
) -> str | None:
    """Warning when the team is not one of the Shares of FLUX's commands. None = fine or unknown."""
    by_team = (shares or {}).get(tag)
    if not by_team or team in by_team:
        return None
    names = teams(shares, tag, default_share)
    wanted = (team or "").lower()
    close: str | None = None
    for name in names:
        if name.lower() == wanted:
            close = name
            break
    if close:
        return (
            f"Equipe sur la farm '{team}' : la farm attend '{close}' (majuscules comprises). "
            f"Sinon les rendus passent dans '{default_share}'."
        )
    cap = (by_team.get(default_share) or {}).get("cap")
    limit = f", plafonnee a {round(cap * 100)} % de la farm" if cap is not None else ""
    return (
        f"Equipe sur la farm '{team}' inconnue de la farm (limits.config : {', '.join(names)}). "
        f"Les rendus passent dans la part '{default_share}'{limit}."
    )


def check_unlock(phrase: str) -> None:
    """Raise LimitsError unless *phrase* is the unlock phrase of the farm screen."""
    if phrase != ENV_PHRASE:
        raise LimitsError("Reglages de la farm verrouilles : phrase incorrecte")


def check_teams(teams: Mapping[str, object], default_share: str = NEUTRAL_DEFAULT_SHARE) -> Teams:
    """{team: {"nominal": 0..1, "cap": 0..1}} with the default share kept. Raises LimitsError."""
    if not isinstance(teams, Mapping) or not teams:
        raise LimitsError("Aucune equipe")
    out: Teams = {}
    for name, row in teams.items():
        if not _TEAM.match(str(name)):
            raise LimitsError(f"Nom d'equipe invalide : '{name}' (lettres, chiffres, _ . -)")
        values = cast("dict[str, object]", row) if isinstance(row, dict) else {}
        nominal, cap = _number(values.get("nominal")), _number(values.get("cap"))
        if nominal is None or not 0 <= nominal <= 1:
            raise LimitsError(f"{name} : part nominale entre 0 et 100 %")
        if cap is None or not 0 < cap <= 1:
            raise LimitsError(f"{name} : plafond entre 1 et 100 %")
        out[str(name)] = {"nominal": nominal, "cap": cap}
    if default_share not in out:
        raise LimitsError(f"La part '{default_share}' est obligatoire (jobs des equipes inconnues)")
    return out


def apply_shares(text: str, teams: Mapping[str, object], default_share: str = NEUTRAL_DEFAULT_SHARE) -> str:
    """Same file with every active Shares block replaced by these teams. Comments and every other
    rule kept as they are; checked by parsing both versions before anything is written."""
    checked = check_teams(teams, default_share)
    newline = "\r\n" if "\r\n" in text else "\n"
    blocks = _share_blocks(text)
    if not blocks:
        raise LimitsError("Aucun bloc Shares dans limits.config : rien a modifier")
    names = [team for team in checked if team != default_share] + [default_share]

    out: list[str] = []
    last = 0
    for start, end in blocks:
        line_start = text.rfind("\n", 0, start) + 1
        prefix = text[line_start:start]
        indent = prefix[: len(prefix) - len(prefix.lstrip(" \t"))]
        rows = [f'{indent}\t"{team}": {_share_row(checked[team])}' for team in names]
        out.append(text[last:start])
        out.append("{" + newline + ("," + newline).join(rows) + newline + indent + "\t}")
        last = end
    out.append(text[last:])
    new = "".join(out)
    _check_same_rules(text, new, checked)
    return new


def _share_row(share: dict[str, float]) -> str:
    return f'{{"nominal": {format(share["nominal"], "g")}, "cap": {format(share["cap"], "g")}}}'


def _share_blocks(text: str) -> list[tuple[int, int]]:
    """(start, end) of the '{...}' of every active "Shares" entry (commented lines skipped)."""
    commented: set[int] = set()
    for number, line in enumerate(text.splitlines()):
        if line.lstrip().startswith(_COMMENT):
            commented.add(number)
    line_of = [0] * (len(text) + 1)
    line = 0
    for i, char in enumerate(text):
        line_of[i] = line
        if char == "\n":
            line += 1

    blocks: list[tuple[int, int]] = []
    for match in re.finditer(r'"Shares"\s*:\s*\{', text):
        if line_of[match.start()] in commented:
            continue
        blocks.append((match.end() - 1, _block_end(text, match.end() - 1, line_of, commented)))
    return blocks


def _block_end(text: str, start: int, line_of: list[int], commented: set[int]) -> int:
    depth = 0
    for i in range(start, len(text)):
        if line_of[i] in commented:
            continue
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    raise LimitsError("limits.config illisible : bloc Shares non ferme")


def _check_same_rules(old: str, new: str, teams: Teams) -> None:
    try:
        same = _rules_without_shares(old) == _rules_without_shares(new)
    except ValueError:
        raise LimitsError("limits.config illisible apres modification : rien n'est ecrit") from None
    if not same:
        raise LimitsError("La modification toucherait d'autres regles que les Shares : rien n'est ecrit")
    for tag, by_team in parse_shares(new).items():
        if by_team != teams:
            raise LimitsError(f"Shares du tag '{tag}' differentes apres modification : rien n'est ecrit")


def _rules_without_shares(text: str) -> object:
    data = cast("dict[str, object]", json.loads(_strip_comments(text)))
    limits = data.get("Limits")
    for spec in cast("dict[str, object]", limits).values() if isinstance(limits, dict) else ():
        if isinstance(spec, dict):
            cast("dict[str, object]", spec).pop("Shares", None)
    return data


def same_text(a: str, b: str) -> bool:
    """Same config file, BOM and line endings aside."""
    return _normalized(a) == _normalized(b)


def _normalized(text: str) -> str:
    return text.lstrip("\ufeff").replace("\r\n", "\n").strip()
