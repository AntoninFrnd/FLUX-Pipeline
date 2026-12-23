# flux_launcher

Finds the DCCs installed on a Windows machine (Maya, Houdini, Nuke, Substance, ZBrush, Marvelous, Photoshop,
Mari, Unreal) and starts them detached from the launcher, with an environment cleaned of the launcher's own
Python runtime. Imports only `flux_runtime` from FLUX (import-linter contract
`flux-launcher-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/install_patterns.py` | launcher keys, exe glob patterns per Program Files root, `FLUX_<NAME>_EXE`, version order |
| `core/command_line.py` | the clean environment, the cmd.exe `start` line, safe quoting |
| `core/ports.py` | `CustomPaths`, `StartProcess`, `DefaultScene`, `EmptySceneStart` |
| `infrastructure/install_scan.py` | glob, Windows registry (Maya, Photoshop), Epic Games Launcher list |
| `infrastructure/file_version.py` | the version in the properties of an exe, when its folders name none (Painter, Designer, Marvelous) |
| `infrastructure/detached_process.py` | `start_detached`: a process that outlives the launcher |
| `services/detection.py` | `Detector`: installed DCCs, candidates, versions, exe chosen by hand, programs next to an exe |
| `services/launching.py` | `Launcher`: start a DCC on a scene or empty on the pipe's frame range |
| `services/bridges.py` | `install_all_bridges` with the installers given |
| `ui/cli.py` | `flux-launcher installed`, `candidates KEY`, `launch KEY [--scene FILE]` |
| `flow_nodes.py` | Flows node pack: `action.run` (Run) opens a file in its software; `use_launcher` plugs the host's launch, alone the DCCs detected here. The only module that imports Flows |

The FLUX backend (`backend/features/launcher/api.py`) plugs in the exe paths chosen in the user settings,
the frame-range startup scripts of `backend/resources/startup` and the Unreal host project (`dcc.api`).
