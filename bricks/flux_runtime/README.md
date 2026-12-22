# flux_runtime

What several FLUX bricks share to run, with no business logic (ADR 0100 point 2). Standard library only, imports
nothing from FLUX (import-linter contract `flux-runtime-is-pure`), Python 3.10 compatible because DCC-side scripts
import it inside Maya 2024.

| Module | Holds |
| --- | --- |
| `logs` | `get_logger(name)` for the "flux" tree: console, daily file in APPDATA/Flux/logs, ring buffer for the UI console (`get_recent_logs`, `clear_logs`) |
| `json_files` | atomic JSON writes, JSONL append under a cross-machine lock (`append_lock`), short read cache, stat validators for ETags |
| `files` | exists that survives a slow share, deletes that clear read-only bits (`force_remove`, `force_rmtree`) |
| `file_operations` | copy, move, list, JSON / text write, zip, image conversion of the v1 actions and the Flows nodes (OpenImageIO imported on use) |
| `pools` | `HEAVY` and `FLOWS` thread pools |
| `host_lock` | `HostLock`: one holder among the workstations through a JSON file on the share |

It only grows by what at least two bricks use.

During the bricks split, `backend/core/{logger,json_manager,executors,host_lock}.py` are aliases of these modules
(the same module object in `sys.modules`), so existing imports and test patches keep working; callers move to
`flux_runtime` brick by brick. `backend/core/__init__.py` puts `src/` on the path in dev (and in Maya), the frozen
backend gets it from the pathex of `packaging/backend.spec`.
