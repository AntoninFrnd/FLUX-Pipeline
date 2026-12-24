# flux_flows

Flows: the node graphs of the pipe (ADR 0057, 0058). The format and its checks, the store (shipped, team, project,
personal), the engine with dry runs and run records, the scheduler with its lock between workstations, the node
registry, the DCC bridges, and the TOOL pages.

**It does not run alone yet.** Six modules import `dcc.api`, the door to the DCC drivers, which still lives in
`backend/`: put `backend/` on the path too.

Needs `flux_runtime`, `flux_naming`, `pydantic` and `PyYAML`; the routes and the server also need `fastapi` and `uvicorn`
(`pip install flux-flows[serve]`). From FLUX it imports those two bricks and `dcc.api`, nothing
else (import-linter contract `flux-flows-imports-only-contracts-naming-runtime-dcc-api`).

What it asks of its host goes through `core/ports.py`: folders, settings, artists, mentions, programs, project archive, job
sending, project roles, Team chat, and the guard of the routes. FLUX answers in `backend/flow_ports.py`. The nodes that need a feature live in the packs of the other bricks,
named by the host with `registry.use_packs` (`backend/brick_table.py`, wired by `backend/node_packs.py`).

| Folder or module | Holds |
| --- | --- |
| `core/` | the v2 format (`model`, `types`), the pages, the publish records, the ports asked of the host; no disk access |
| `infrastructure/` | where flows, pages and runs are saved, the event bus, the lock between hosts |
| `services/` | the validation (`validate`, `check_*`), the runs (`engine`, `run_values`, `run_record`, `scheduler`, `direct_run`), rights, page data, chat commands |
| `nodes/` | the registry, the node contract, the built-in nodes, one module per DCC |
| `bridges/` | DCC sessions, headless DCCs, extension bridges and their templates |
| `ui/` | the HTTP routes (`router`, one module per subject in `routes/`), a small server for them alone, the command line |
| `shipped/` | the flows, DCC nodes, pages and boards delivered with FLUX, read only |

Tests: `tests/` holds what runs with the brick alone; everything that needs a DCC door, a node pack or a route is in
`backend/tests/test_flux_flows/`.

The full notes, file by file, are in `CONTEXT.md` (French).

Command line, from `backend/`:

- `python flux_cli.py flows run NAME [--project P] [--dry]` runs a flow and prints its record.
- `python flux_cli.py flows serve [--port N] [--scheduler]` serves the routes without the FLUX backend. It listens on
  127.0.0.1 only and applies the rule of the backend: a web page needs the API token (`X-Flux-Token`, WebSockets
  included), a local script does not. The token is `FLUX_API_TOKEN` when set, else a new one nobody else knows. The port
  is 8765 when free, else a free one, always written in `%APPDATA%/FLUX/flows_port`. The scheduler is off unless asked.
  `python -m flux_flows.ui.cli serve` plugs no host, so no guard: it refuses to start.
