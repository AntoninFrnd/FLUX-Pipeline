# flux_system

The app's housekeeping: the disk page read from a per-project pipeline index (ADR 0093, never used to decide a write),
the FLUX and Flows manuals copied into FLUX_DOC (ADR 0049), the Flows manual built from `docs/user/flows/`, and the
uninstall cleanup run by the FLUX uninstaller. Imports only `flux_runtime` from FLUX (import-linter contract
`flux-system-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/pipeline_index.py` | index file name, version, shape check |
| `core/disk_view.py` | the disk page payload: heaviest files, per-project totals, oldest scan |
| `core/flows_markdown.py` | the Markdown subset of docs/user/flows turned into HTML |
| `core/flows_page.py` | fixed parts of the Flows page: family colors, extra CSS, script, cover |
| `core/ports.py` | `ProjectsDir`, `OptionalDir`, `ExePathOf`, `DccTools`, `DccDriver`, `HoudiniDriver`, `ShelfTools` |
| `infrastructure/index_files.py` | `PipelineIndexes`: walk a project, write the index atomically, read it back |
| `infrastructure/machine_folders.py` | the app data folders and temp traces FLUX writes on a machine |
| `services/disk_usage.py` | `DiskUsage`: scan (index only) and refresh (walk + rewrite) |
| `services/manual_shelf.py` | `ManualShelf`: copy the manuals into FLUX_DOC, remove the old FLUX_UPDATE copy, pick the one to show |
| `services/flows_manual.py` | `FlowsManual`: build and write FLUX_Flows.html |
| `services/uninstaller.py` | `Uninstaller`: plan (read only) and cleanup, one step never blocks the others |
| `ui/cli.py` | `flux-system flows-manual`, `disk-usage`, `disk-refresh` |

The FLUX backend (`backend/features/system/api.py`) plugs in the projects folder, the setup folder name, FLUX_DOC and
FLUX_UPDATE, the bundled manuals, the DCC drivers (`dcc.api`), the shelf installer (`features.shelf_manager.api`) and
the DCC exe paths of the user settings.
