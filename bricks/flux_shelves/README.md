# flux_shelves

The FLUX shelves of the DCCs of one machine: the single Maya shelf built from the ticked tools (and its icons), the
Houdini shelf with the FLUX HDAs built live from source (staged copy while Houdini is closed, reloaded in the open
sessions), the ZBrush interface with its bridge, the Unreal host project, the refresh at backend start, the traces
removed at uninstall and the old FLUX files left after a reinstall.
Imports only `flux_runtime` from FLUX (import-linter contract `flux-shelves-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/maya_tools.py` | the Maya tool catalogue, the saved selection rule, the shelf_Flux.mel composition |
| `core/hda_builds.py` | the FLUX HDA list, the build report, the scripts run inside Houdini |
| `core/ports.py` | `Prefs`, `Houdini`, `BuildHda`, `Bridges` (Unreal, ZBrush bridge, Maya autostart) |
| `infrastructure/user_dirs.py` | `UserDirs`: Maya / Houdini user folders, Documents from the registry, staging folder |
| `infrastructure/hda_files.py` | FLUX HDA recognition, copies, Houdini backup purge |
| `infrastructure/standalone.py` | the CLI's ports: one prefs file, no live Houdini, no DCC driver |
| `services/maya_shelf.py` | `MayaShelf`: selection, build, install, remove, refresh, uninstall traces |
| `services/houdini_hdas.py` | `HoudiniHdas`: live build, staged install, session check, removal |
| `services/houdini_shelf.py` | `HoudiniShelf`: Flux.shelf with the HDAs, reload in open sessions |
| `services/zbrush_ui.py` | `ZBrushUi`: FLUX interface file, the artist's kept aside, bridge |
| `services/stale_files.py` | `StaleFiles`: old FLUX files with the reason, removal of what a fresh scan lists |
| `services/shelves.py` | `Shelves`: versions, status, install, remove per DCC, reconcile at start |
| `services/kit.py` | `assemble`: every service wired on one set of ports |
| `ui/cli.py` | `flux-shelves --resources R versions DCC`, `install` / `remove DCC VERSION`, `tools`, `stale` |

The FLUX backend (`backend/features/shelf_manager/api.py`) plugs in its per-machine config, the live Houdini sessions
(`dcc.api`, `core.dcc_instances`), the HDA builders of its Houdini driver, the Unreal / ZBrush / Maya drivers and
`backend/resources/shelves`.
