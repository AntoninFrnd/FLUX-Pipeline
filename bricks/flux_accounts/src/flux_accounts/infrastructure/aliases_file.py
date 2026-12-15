"""The alias table file: {"aliases": {"OLD": "NEW"}}, on the shared drive.

Reads go through the short flux_runtime cache (every reader of a log resolves names); a rename writes under a lock
held across workstations, so two renames at once never lose one.
"""

from __future__ import annotations

from pathlib import Path

from flux_runtime.json_files import append_lock, cached_read_json, read_json, sig_token, stat_sig, write_json

from flux_accounts.core.aliases import AliasTable, clean_table, with_rename


def read_table(path: Path) -> AliasTable:
    """The table stored in *path*, {} when the file is missing or broken."""
    return clean_table(cached_read_json(path))


def record_rename(path: Path, old: str, new: str) -> AliasTable:
    """Add OLD -> NEW to the table in *path* (kept flat); raises OSError when it could not be written."""
    with append_lock(path):
        table = with_rename(clean_table(read_json(path)), old, new)
        if not write_json(path, {"aliases": table}):
            raise OSError(f"Ecriture de {path.name} impossible")
    return table


def table_token(path: Path) -> str | None:
    """A short token that changes with the file, None while it does not exist."""
    return sig_token(stat_sig(path))
