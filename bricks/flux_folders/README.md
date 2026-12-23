# flux_folders

The folders of a project on disk: project.json (identity and settings, ADR 0006 / 0011), the standard tree of a new
project, asset / sequence / shot folders and their tokens (ADR 0097), the template presets of a project, the render
scene of a sequence built in an isolated hython (ADR 0037) and the folder locks.
An asset or a shot starts empty: its step and task folders are born with a publish, a saved work or by hand, with a listed
or a free name (ADR 0103). `user/<ARTIST>/` is the free space of an artist: FLUX creates it, and no publish, sync, rename or archive enters it.
Imports only `flux_runtime` and `flux_naming` (import-linter contract `flux-folders-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/ports.py` | `TokenStore`, `ProjectSetup`, `DocumentStore`, `HdaSource` and the callable ports |
| `core/project_schema.py` | `PROJECT_SCHEMA`, defaults, healing, settings merge, resolution, work profiles |
| `core/relative_path.py` | "Copy Path Relative": a project path as `$PROD/$SEQ/$SHOT/$ASSET` |
| `core/scene_scripts.py` | the hython script of the sequence render scene |
| `infrastructure/hython.py` | `run_offline`: a script in an isolated hython, its result back |
| `infrastructure/preset_library.py` | `<project>/template/presets.json`: slots, link, drop, New Scene copy |
| `infrastructure/standalone.py` | the CLI's ports: `_flux_setup/`, no repository |
| `services/project_config.py` | `ProjectConfigs`: read, create / heal (O_EXCL, conflict copies), settings, profiles |
| `services/projects.py` | `Projects`: create (tree, `user/<ARTIST>`, tokens, config, templates, Painter presets), list |
| `services/assets.py` | `Assets`: create, list, heal the tokens (steps included) from the folders on disk |
| `services/sequences.py` | `Sequences`: labels, sequences, shots, Production update |
| `services/task_folders.py` | `TaskFolders`: a step / task or work folder by hand, its path shown first, reserved names |
| `services/render_scenes.py` | `RenderScenes`: built-in presets, plan, build (sync / background), opened as a copy |
| `services/locks.py` | `Locks`: load, set, setup folder always locked |
| `ui/cli.py` | `flux-folders projects ROOT`, `config PROJECT`, `presets PROJECT` |

The FLUX backend (`backend/features/folder_manager/api.py`) plugs in `core.tokens_store`, `core.project_setup`,
the repository, the launcher's hython, `dcc.api` (HDA build code, Painter presets),
`features.usd` (stage shots, shot stage) and `backend/resources/scenes/houdini`.
