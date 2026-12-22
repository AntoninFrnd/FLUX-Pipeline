# flux_dispatcher

Sends work to the dispatcher of the pipe, never to a named farm manager (ADR 0067). A job is a list of tasks; each
task starts a program declared in the settings (a white list, no shell). Imports only `flux_runtime` from FLUX
(import-linter contract `flux-dispatcher-imports-only-runtime`), except its Flows node pack.

| Layer | Holds |
| --- | --- |
| `core/jobs.py` | `DispatchJob`, `DispatchTask`, `DispatchError`, states, job ids `<backend>:<id>`, the `JobBackend` port |
| `core/settings.py` | defaults, project-over-pipe merge, checks, `program_executable` (the white list) |
| `infrastructure/settings_files.py` | reads the pipe and project `dispatcher.json` |
| `infrastructure/local_backend.py` | `LocalBackend`: subprocesses on this workstation, `max_parallel` slots |
| `services/dispatching.py` | `Dispatcher`: backends and settings locator injected; submit, status, cancel |
| `flow_nodes.py` | Flows node pack (ADR 0100 point 2): Submit, JobStatus, WaitJob, CancelJob; imports the Flows node registry and contract only; `use_dispatcher` plugs the host's dispatcher |
| `ui/cli.py` | `flux-dispatcher settings`, `flux-dispatcher run PROGRAM [ARGS...]` (local backend) |

The FLUX backend (`backend/features/dispatcher/api.py`) builds the `Dispatcher` with the settings files of a FLUX
project and two backends: this brick's `LocalBackend` and its own Tractor backend (render.json settings, Alfred
script, Tractor bridge), which leaves with the render brick. The RenderShot job planner stays there too (it needs
render and USD).

The backend names the pack in `backend/brick_table.py`; `backend/node_packs.py` plugs the door's dispatcher into it before Flows loads
it. Without a host, the nodes use a local-only dispatcher with no settings files.
