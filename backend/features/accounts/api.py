"""Public door of accounts: the only module other code imports from features.accounts.

Accounts are the identity base of FLUX: the artist identifier built from first + last name, the
optional password, the aliases kept after a rename, and the local identity of this machine
(including a supervisor's entry into another account). Names that read vaguely once out of their
module get a plain alias here (refusal -> sup_entry_refusal, forget -> forget_local_identity).
"""

from __future__ import annotations

from features.accounts.alias_views import alias_etag, resolve_calendar_items, resolve_production_doc
from features.accounts.aliases import follow_rename, is_retired_name, load_aliases, resolve_user, same_user
from features.accounts.identity import FIRST_NAME_KEY, LAST_NAME_KEY, make_user_id, taken_names, write_profile
from features.accounts.local_identity import current_entry as current_sup_entry
from features.accounts.local_identity import forget as forget_local_identity
from features.accounts.local_identity import local_identity, open_entry, set_local_identity
from features.accounts.local_identity import refusal as sup_entry_refusal
from features.accounts.passwords import (
    PASSWORD_KEY,
    can_enter,
    remember_on_this_pc,
    set_password,
    validate_new_password,
)

__all__ = [
    "FIRST_NAME_KEY",
    "LAST_NAME_KEY",
    "PASSWORD_KEY",
    "alias_etag",
    "can_enter",
    "current_sup_entry",
    "follow_rename",
    "forget_local_identity",
    "is_retired_name",
    "load_aliases",
    "local_identity",
    "make_user_id",
    "open_entry",
    "remember_on_this_pc",
    "resolve_calendar_items",
    "resolve_production_doc",
    "resolve_user",
    "same_user",
    "set_local_identity",
    "set_password",
    "sup_entry_refusal",
    "taken_names",
    "validate_new_password",
    "write_profile",
]
