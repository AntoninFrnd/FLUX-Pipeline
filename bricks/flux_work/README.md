# flux_houdini_work

FLUX Work (ADR 0051, ADR 0090): the versions of a Houdini work scene. One task folder per (seq, shot, step), `wNNN`
scenes taken by an atomic create and never overwritten, the indicative lock, the template copied into `w000`, the
autosave copies of this machine and their recovery as the next version, the cleaner of the Houdini backups
(ADR 0092) and the render <-> Production Timeline compare. Houdini writes the scenes itself (ADR 0005).
Imports only `flux_runtime` from FLUX (import-linter contract `flux-houdini-work-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/ports.py` | `Document`, `IndexedDirs` (pipeline index folders), `Timeline` (Production lookups) |
| `core/render_sync.py` | three-way compare scene / base version / Timeline: plan, then apply into production.json |
| `infrastructure/work_store.py` | versions, reservation, commit, abort, templates, `start_work`, `identify`, lock, status |
| `infrastructure/autosave.py` | interval setting, local root, rotating slots, the copy to propose, `recover` |
| `services/backup_cleaner.py` | `scan` (index or walk) and `apply` (walk, journal) of the old backups and autosaves |
| `ui/cli.py` | `flux-houdini-work status FOLDER`, `identify SCENE`, `autosave`, `backups PROJECT_DIR NAME` |

The FLUX backend (`backend/features/houdini_work/api.py`) plugs in where a task folder lives (project tokens and
`flux_naming` layout), the templates shipped in `backend/resources/scenes/houdini/work`, the pipeline index of
`features.system` and the Timeline lookups of `features.production`.
