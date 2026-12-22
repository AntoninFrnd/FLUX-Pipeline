# flux_render

Farm renders through Tractor (ADR 0015): the Alfred job script of a husk render (Karma or RenderMan, freeze at start,
denoise), the external Python 2.7 bridge that talks to the engine, blade states and machine targeting, the farm
Shares of the engine's limits.config, the team settings of render.json over the studio environment file (ADR 0063),
the exit codes seen on failed renders, and the freeze of LAST pointers before a submit (ADR 0009 / 0017).
Imports only `flux_runtime` from FLUX (import-linter contract `flux-render-imports-only-runtime`), plus Flows in its node pack.

| Layer | Holds |
| --- | --- |
| `core/job_spec.py` | `RenderJobSpec`, its checks, chunks, the Alfred script, Tcl quoting |
| `core/farm_targets.py` | blade states, rooms, host groups, service expression, % of the farm |
| `core/limits_config.py` | Shares of limits.config: parse, team warning, checked rewrite |
| `core/studio_env.py` | the studio environment keys, neutral defaults, checks, room pattern |
| `core/team_rules.py` | render.json keys, defaults, checks, priority / denoise / Houdini requirements |
| `core/ports.py` | `LastTarget`, `ShotStages` (the pipe's publish store and stage writer) |
| `infrastructure/tractor_bridge.py` | the bridge subprocess, job files, spool, reads, actions on the user's jobs |
| `infrastructure/engine_config.py` | limits.config over HTTP (cached) and its write in the engine folder |
| `infrastructure/farm_paths.py` | UNC form of a mapped drive path |
| `infrastructure/image_sequence.py` | the sequence behind a frame, a pattern or a folder |
| `infrastructure/usd_audit.py` | the dependency closure of a USD (pxr) |
| `services/render_settings.py` | the studio environment file, render.json, the effective settings |
| `services/exit_code_log.py` | the exit codes store beside render.json |
| `services/freeze.py` | freeze of a USD or a shot stage, render version folders |
| `farm_scripts/` | the bridge and the freeze-at-start script: data run by Tractor's / Houdini's Python, Python 2.7 and 3, out of the style gate |
| `flow_nodes.py` | Flows node pack: `dispatcher.render_shot` (RenderShot); `use_render_host` plugs who plans and sends the render, alone it says there is none. The only module that imports Flows |
| `ui/cli.py` | `flux-render alf SPEC.json`, `sequence PATH`, `env FILE`, `shares LIMITS_CONFIG` |

The FLUX backend (`backend/features/render/api.py`) plugs in where render.json and the studio environment file live
(`core.paths`, `core.studio_config`), the LAST pointer reader (`core.publish_store`), the shot stage writer
(`features.usd`) and the shot render folder (`core.tokens_store` + `flux_naming`).
