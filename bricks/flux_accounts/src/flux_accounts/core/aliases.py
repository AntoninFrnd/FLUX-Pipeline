"""Old artist name -> current name, so a rename keeps the history.

Chat, mentions and activity are append-only logs and other documents are written whole by clients: nothing is
rewritten on rename. Readers map every stored name through resolve_user() before showing or comparing it.
The table is kept flat (A -> B then B -> C is stored as A -> C, B -> C), so a lookup is one get(). A retired name is
never given to another artist: its history would follow.
"""

from __future__ import annotations

from typing import TypeVar, cast

from flux_accounts.core.names import normalize_name

# {OLD: CURRENT}, both upper case.
AliasTable = dict[str, str]

Stored = TypeVar("Stored")


def clean_table(raw: object) -> AliasTable:
    """The table of a stored {"aliases": {...}} document; {} for anything else."""
    if not isinstance(raw, dict):
        return {}
    stored = cast("dict[str, object]", raw).get("aliases")
    if not isinstance(stored, dict):
        return {}

    table: AliasTable = {}
    for old, new in cast("dict[object, object]", stored).items():
        old_name, new_name = normalize_name(old), normalize_name(new)
        if old_name and new_name and old_name != new_name:
            table[old_name] = new_name
    return table


def resolve_user(name: Stored, table: AliasTable) -> Stored | str:
    """The current name of *name*; *name* itself (same object) when it is not a renamed artist's string."""
    if not name or not isinstance(name, str):
        return name
    return table.get(normalize_name(name), name)


def same_user(first: object, second: object, table: AliasTable) -> bool:
    """True when *first* and *second* are the same artist (case ignored, renames followed)."""
    if not first or not second:
        return False
    return normalize_name(resolve_user(first, table)) == normalize_name(resolve_user(second, table))


def is_retired_name(name: object, table: AliasTable) -> bool:
    """True when *name* belonged to an artist who was renamed since."""
    return normalize_name(name) in table


def can_take_name(old: str, new: str, table: AliasTable) -> bool:
    """True when artist *old* may be renamed *new*: a free name, or one that was *old*'s own."""
    new_name = normalize_name(new)
    return new_name not in table or table[new_name] == normalize_name(old)


def old_names_of(current: str, table: AliasTable) -> set[str]:
    """Every retired name that now points to *current*."""
    current_name = normalize_name(current)
    return {old for old, new in table.items() if new == current_name}


def with_rename(table: AliasTable, old: str, new: str) -> AliasTable:
    """A copy of *table* with OLD -> NEW added, kept flat."""
    old_name, new_name = normalize_name(old), normalize_name(new)

    # NEW is a live name again (a rename back); every name that led to OLD now leads to NEW.
    renamed: dict[str, str] = {}
    for retired, current in table.items():
        renamed[retired] = new_name if current == old_name else current
    renamed.pop(new_name, None)
    renamed[old_name] = new_name

    flat = {retired: current for retired, current in renamed.items() if retired != current}
    return dict(sorted(flat.items()))
