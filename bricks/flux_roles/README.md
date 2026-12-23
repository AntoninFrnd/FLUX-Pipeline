# flux_roles

Roles of the artists on a project: junior < artist < lead < supervisor, the minimum role of each guarded action, who
may give which role (the last supervisor is never demoted, a project without one can be claimed), and the
supervisor's password-free entry into another artist's account on their own project, logged in `sup_access.jsonl`.
Imports only `flux_runtime` from FLUX (import-linter contract `flux-roles-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/ranks.py` | ranks, guarded actions, names, assignable roles, the set-role rule, the rows of the summary |
| `core/errors.py` | `RoleError` (role too low, change refused) |
| `core/ports.py` | `RolesLocation`, `ActiveUser`, `LegacySupervisors`, `CurrentName`, `EntryRefusal`, `ValidName`, `IdentityStore`, `ActiveProject`, `WriteJournal` and the plain defaults |
| `infrastructure/roles_file.py` | roles.json read / write / lock, the entry journal line |
| `services/project_roles.py` | `ProjectRoles`: read, who is on the project, role_of, can, require, set_role, remove, forget, claim, init, summary |
| `services/supervisor_entry.py` | `SupervisorEntry`: who enters freely, enter and leave, the journal |
| `ui/cli.py` | `flux-roles --file F show`, `init`, `set`, `remove`, `claim` |

The FLUX backend (`backend/features/roles/api.py`) plugs in the project setup folder, the active user, the studio's
legacy supervisors, the account aliases (renamed artists), the accounts' local identity and supervisor entry, the
artist name rule and the active project.
