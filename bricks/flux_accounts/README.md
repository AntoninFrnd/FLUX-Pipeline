# flux_accounts

Artist accounts: the identifier built from first and last name (ADR 0079, never given twice), the optional password
(salted scrypt, a safeguard, not a security boundary) and "remember me on this PC", the alias table kept after a
rename so old logs show the current name, and the identity of the workstation with a supervisor's entry into another
account. Imports only `flux_runtime` from FLUX (import-linter contract `flux-accounts-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/names.py` | identifier rules: accents, initials, shortest free prefix, rename identifier, display name |
| `core/aliases.py` | alias table rules: resolve, same artist, retired name, rename kept flat |
| `core/passwords.py` | password record: hash, verify, length rule, fingerprint |
| `core/errors.py` | `AccountError` (name refused, unknown artist) |
| `core/ports.py` | `UserRecords`, `MachinePrefs`, `AliasesLocation`, `ValidName`, `ActiveUser` |
| `infrastructure/aliases_file.py` | the alias table file: cached read, locked rename, change token |
| `infrastructure/account_folder.py` | one plain folder of artists and prefs, for the command line |
| `services/aliases.py` | `Aliases`: table, resolve, same artist, record a rename, follow a rename |
| `services/profiles.py` | `Profiles`: taken names, new and rename identifiers, display profile |
| `services/passwords.py` | `Passwords`: set, check, enter, remember on this PC, hash upgrade |
| `services/local_identity.py` | `LocalIdentity`: who authenticated here, the supervisor entry and its refusal |
| `services/artist_rename.py` | `ArtistRename`: checks, records move, alias, identity follows |
| `ui/cli.py` | `flux-accounts --folder F list`, `new-id`, `rename`, `resolve`, `password`, `check` |

The FLUX backend (`backend/features/accounts/api.py`) plugs in the user_spec/ records and their User.json, the alias table
in config/, the artist name rule, the per-machine config and the active user, which it follows after a rename.
