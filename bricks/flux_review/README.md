# flux_review

Opens pipeline videos in Keyframe Pro (retake 09). With the external API (licensed Keyframe Pro only) it builds
a project: one timeline with the asked videos in order, the other videos of the same folders imported beside it,
every source named as asked. Without it (demo mode, API off) it opens the first file on the command line and says
so. Nothing is copied and nothing is published. Imports only `flux_runtime` and `flux_naming` from FLUX
(import-linter contract `flux-review-imports-only-runtime-and-naming`).

| Layer | Holds |
| --- | --- |
| `core/media.py` | the extensions Keyframe plays, `MediaItem`, the version names of a /ref folder |
| `core/errors.py` | `KeyframeError` and its codes |
| `core/ports.py` | `ConfiguredExe`, `StartPlayer` |
| `infrastructure/keyframe_api.py` | `KeyframeClient`: the framed JSON protocol on 127.0.0.1:18181, `port_open` |
| `infrastructure/install_scan.py` | `find_installed`: Keyframe* folders of Program Files and LOCALAPPDATA |
| `infrastructure/media_files.py` | playable items, sibling videos of a folder |
| `infrastructure/detached_process.py` | `start_detached`: Keyframe outlives the caller |
| `services/player.py` | `KeyframePlayer`: status, open through the API, command-line fallback |
| `ui/cli.py` | `flux-review status`, `open FILE... [--title T] [--no-siblings]` |

The FLUX backend (`backend/features/review/api.py`) plugs in the Keyframe exe chosen in the user settings
(`config.json` `dcc_paths` entry `keyframe`).
