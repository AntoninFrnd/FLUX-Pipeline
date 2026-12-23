# flux_production

The planning of a project (production.json: sequences, shots, assets, their step rows and progress), linked at
read time to the publishes and to what exists on disk, free steps and tasks included; the folder of each entity, mirrored
create-only from the planning (a declared step stays in production.json, without an empty folder, ADR 0103)
and moved into `<project>/ARCHIVE` when deleted (never a hard delete); the sequence / shot locks and
renames; the /ref media of each step and the Timeline auto edit export (OTIO, EDL, H.264 through an external
ffmpeg). Imports only `flux_runtime` and `flux_naming` from FLUX (import-linter contract
`flux-production-imports-only-runtime-and-naming`).

| Layer | Holds |
| --- | --- |
| `core/planning.py` | schema, version hash, ids, the edits of the planning |
| `core/reconcile.py` | publishes and disk folders linked to (entity, step row, task) |
| `core/tombstones.py` | deleted / renamed sequences and shots stay gone |
| `core/locks.py` | sequence / shot locks, the records a save may not change |
| `core/entity_paths.py` | entity and step folders from the tokens (ADR 0097 layout) |
| `core/media.py`, `core/timelines.py` | /ref formats and names, EDL and OTIO |
| `core/ports.py` | `DocumentStore`, `TokenBook`, `ModifLog`, `ProjectFolders`, `ResolveRel` |
| `infrastructure/` | entity folders and the archive move, disk scan, read cache, ffmpeg |
| `services/` | `Plannings`, `EntityArchive`, `DiskSync`, `Renaming`, `RefMedia`, `export_montage` |
| `ui/cli.py` | `flux-production scan PROJECT`, `folder PROJECT KIND`, `ffmpeg` (read-only) |
| `flow_nodes.py` | Flows node pack (ADR 0100 point 2): ProjectInfo, AssetInfo, ShotInfo, ListAssets, ListShots, Archive (ids `flux.*`); imports the Flows node registry, contract, path helpers and patterns only; `use_production` plugs the host's projects, plannings and token books |

The FLUX backend (`backend/features/production/api.py`) plugs in its metadata repository, its token store, the
modif logs, the folder manager, the setup-folder routing and the current user, at each call; the HTTP routes stay
in `backend/routers/production.py` and go through that door.
