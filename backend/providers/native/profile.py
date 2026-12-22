# Native Profile provider: display data of the FLUX keys (entity kinds, asset types,
# steps, statuses).
#
# Keys come from flux_naming/constants.py (default types and asset / shot steps) and, for
# a project, from its tokens.json (type, step, step_shot lists, values lowercase).
# Labels, colors and order are the ones the front hardcodes today (Production/util.ts,
# tracking.ts, i18n.tsx), moved here so step 5 can drop the TS copies. A key with no
# display data shows its own value. Statuses are upper-case codes, not token values.

from __future__ import annotations

from collections.abc import Iterable

from core.paths import get_project_path
from core.tokens_store import load_tokens
from flux_contracts import Profile, ProfileEntry, make_key
from flux_naming.constants import DEFAULT_ASSET_STEPS, DEFAULT_SHOT_STEPS, DEFAULT_TYPES

# Unknown keys sort after the known ones, by key.
_UNKNOWN_ORDER = 1000

_ENTITY = (
    ("asset", "Asset", "Assets"),
    ("sequence", "Sequence", "Sequences"),
    ("shot", "Shot", "Shots"),
)

# (value, label, plural, color, order). Order = Production CATEGORY_ORDER, then the rest.
_TYPE = (
    ("char", "Chara", "Chara", "var(--prod-chara)", 0),
    ("env", "Enviro", "Enviro", "var(--prod-env)", 1),
    ("props", "Props", "Props", "var(--prod-props)", 2),
    ("fxrig", "FX Rig", "FX Rigs", "var(--prod-fx)", 3),
    ("set", "Set", "Sets", "", 4),
)

# (value, label, order): department names of tracking.ts DEFAULT_DEPARTMENTS.
_STEP = (
    ("geo", "Modeling", 0),
    ("rig", "Rigging", 1),
    ("shading", "Look", 2),
    ("groom", "Groom", 3),
    ("cfx", "CFX", 4),
    ("anim", "Animation", 10),
    ("layout", "Layout", 11),
    ("fx", "FX", 12),
    ("crowd", "Crowd", 13),
    ("light", "Lighting", 14),
    ("render", "Rendering", 15),
    ("comp", "Compositing", 16),
    ("mult", "Mult", 90),
    ("ref", "Reference", 91),
)

# tracking.ts STATUS_TOKENS / STATUS_LABELS (UI language is French).
_STATUS = (
    ("TODO", "À faire"),
    ("WIP", "En cours"),
    ("WFA", "En attente de validation"),
    ("RTK", "Retake demandé"),
    ("APPROVED", "Validé"),
)


def _base_entries() -> dict[str, ProfileEntry]:
    entries: dict[str, ProfileEntry] = {}

    def put(entry: ProfileEntry) -> None:
        entries[entry.key] = entry

    for order, (value, label, plural) in enumerate(_ENTITY):
        put(ProfileEntry(make_key("entity", value), label, plural, order=order))
    for value, label, plural, color, order in _TYPE:
        put(ProfileEntry(make_key("type", value), label, plural, color=color, order=order))
    for value, label, order in _STEP:
        put(ProfileEntry(make_key("step", value), label, order=order))
    for order, (value, label) in enumerate(_STATUS):
        put(ProfileEntry(make_key("status", value), label, order=order))
    _add_tokens(entries, DEFAULT_TYPES, (*DEFAULT_ASSET_STEPS, *DEFAULT_SHOT_STEPS))
    return entries


def _add_tokens(entries: dict[str, ProfileEntry], types: Iterable[object], steps: Iterable[object]) -> None:
    """Add a bare entry for every token value that has no display data yet."""

    def bare(domain: str, value: object) -> None:
        token = str(value).strip().lower()
        if not token:
            return
        key = make_key(domain, token)
        if key not in entries:
            entries[key] = ProfileEntry(key, token, order=_UNKNOWN_ORDER)

    for value in types:
        bare("type", value)
    for value in steps:
        bare("step", value)


class NativeProfile:
    """ProfileProvider over flux_naming/constants.py + the project's tokens.json."""

    def get_profile(self, project: str | None = None) -> Profile:
        entries = _base_entries()
        if project:
            tokens = load_tokens(get_project_path(project))
            _add_tokens(
                entries, tokens.get("type") or [], (*(tokens.get("step") or []), *(tokens.get("step_shot") or []))
            )
        return Profile(entries)
