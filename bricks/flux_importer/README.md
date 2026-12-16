# flux_importer

Resolves which published file a DCC loads for a pipeline entity (ADR 0097: an asset or a shot, its step, task and
variant, at `last` or `vNNN`), lists a project's folders and files for the file browser, and tells which scene
imports are behind their published file (ADR 0017). Imports only `flux_runtime` and `flux_naming` from FLUX
(import-linter contract `flux-importer-imports-only-runtime-and-naming`).

| Layer | Holds |
| --- | --- |
| `core/entity.py` | `ENTITY_KEYS`, an entity's normal form and publish base, the menus of the tokens, path -> tokens |
| `core/import_formats.py` | which format a DCC loads first when a publish holds several |
| `core/tracking.py` | frozen (vNNN) imports, the status of a tagged import, the one-line summary |
| `core/ports.py` | `PublishStore`, `LoadTokens`, `ReadModifLogs` |
| `infrastructure/project_files.py` | folders and files of a project, the stamp of a published file |
| `infrastructure/frame_sequence.py` | a frame sequence of a version folder |
| `infrastructure/ttl_cache.py` | `TtlCache`: menu scans kept a few seconds |
| `services/resolver.py` | `ImportResolver`: projects, token menus, variants, versions, the file to load |
| `services/browser.py` | `FileBrowser`: the newest modif-log entry of a file |
| `services/update_plan.py` | `plan_updates`: the status of every tagged import of a scene |
| `ui/cli.py` | `flux-importer folders`, `files`, `path-tokens`, `stamp` |

The FLUX backend (`backend/features/importer/api.py`) plugs in its publish store (`core.publish_store`), the project
tokens and the modif logs. Alone, the command line has no publish store, so it does not resolve entities. The USD
load half of the importer (animation layers, library items, load targets, USD probe) stays in the backend, inside
the USD block, until the USD rewrite.
