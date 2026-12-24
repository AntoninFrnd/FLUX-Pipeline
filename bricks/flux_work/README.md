# flux_work

FLUX Work (ADR 0051, ADR 0090, ADR 0103): the versions of a work scene. One folder per entity (asset, shot
or sequence), software and step, `<entity>/work/<software>/<step>/`, born with its first save or by hand; `wNNN`
scenes taken by an atomic create and never overwritten, the indicative lock, the template copied into `w000`, the
autosave copies of this machine and their recovery as the next version, the cleaner of the Houdini backups
(ADR 0092). The software writes its scene itself (ADR 0005).
Imports only `flux_runtime` from FLUX (import-linter contract `flux-work-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/ports.py` | `Document`, `IndexedDirs` (pipeline index folders) |
| `core/work_ref.py` | `WorkRef`: the entity, the software and the step of a work |
| `infrastructure/work_store.py` | versions, reservation, commit, abort, templates, `start_work`, `identify`, lock, status |
| `infrastructure/autosave.py` | interval setting, local root, rotating slots, the copy to propose, `recover` |
| `services/save_open_scene.py` | the scene open in the software becomes the next version, after the questions |
| `services/add_scene.py` | a scene file of the artist is copied as the next version |
| `services/open_scene.py` | go on from a saved version (a copy, named as the next one) or start a task on a new scene |
| `services/backup_cleaner.py` | `scan` (index or walk) and `apply` (walk, journal) of the old backups and autosaves |
| `ui/cli.py` | `flux-work status FOLDER`, `identify SCENE`, `autosave`, `backups PROJECT_DIR NAME` |

The FLUX backend (`backend/features/work/api.py`) plugs in where a task folder lives (project tokens and
`flux_naming` layout), the templates shipped in `backend/resources/scenes/houdini/work` and the pipeline index of
`features.system`.
