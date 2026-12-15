"""flux_accounts: artist identifiers, optional passwords, aliases after a rename, the workstation's identity.

Public names are re-exported here; the layers below are the brick's own business.
"""

from flux_accounts.core.aliases import AliasTable
from flux_accounts.core.errors import AccountError
from flux_accounts.core.names import make_user_id
from flux_accounts.core.passwords import PASSWORD_KEY, validate_new_password
from flux_accounts.core.ports import (
    ActiveUser,
    AliasesLocation,
    Entry,
    MachinePrefs,
    UserData,
    UserRecords,
    ValidName,
    any_non_empty_name,
)
from flux_accounts.services.aliases import Aliases
from flux_accounts.services.artist_rename import ArtistRename
from flux_accounts.services.local_identity import LocalIdentity
from flux_accounts.services.passwords import Passwords
from flux_accounts.services.profiles import FIRST_NAME_KEY, LAST_NAME_KEY, Profile, Profiles

__all__ = [
    "FIRST_NAME_KEY",
    "LAST_NAME_KEY",
    "PASSWORD_KEY",
    "AccountError",
    "ActiveUser",
    "AliasTable",
    "Aliases",
    "AliasesLocation",
    "ArtistRename",
    "Entry",
    "LocalIdentity",
    "MachinePrefs",
    "Passwords",
    "Profile",
    "Profiles",
    "UserData",
    "UserRecords",
    "ValidName",
    "any_non_empty_name",
    "make_user_id",
    "validate_new_password",
]
