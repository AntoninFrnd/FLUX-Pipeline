# flux_settings

Advanced settings: the switches of one machine (publish conform .tx, USD proxy, portable paths, copy caps, Flows
hooks and scheduler, Houdini autosave and backup cleaner), saved in its prefs and applied to the environment the pipe
reads, and the editable part of a project's project.json (fps, resolution, USD units, OCIO, env, LIVE storage).
Imports only `flux_runtime` from FLUX (import-linter contract `flux-settings-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/switches.py` | the switch list (env var, kind), value checks, env text, saved rows kept |
| `core/project_settings.py` | editable keys, the page's view, merge, storage and env value checks |
| `core/errors.py` | `SettingError` (a `ValueError`: unknown setting, value refused, write failed) |
| `core/ports.py` | `MachinePrefs`, `Environment`, `EffectiveValue`, `ProjectFiles` |
| `infrastructure/settings_files.py` | one prefs file and a plain `<project>/project.json`, for the command line |
| `services/machine_switches.py` | `MachineSwitches`: apply saved at start, read with source, save and clear |
| `services/project_settings.py` | `ProjectSettings`: read the view, validated write |
| `ui/cli.py` | `flux-settings --prefs F switches`, `set NAME VALUE`, `project P [--change JSON]` |

The FLUX backend (`backend/features/settings/api.py`) plugs in its per-machine config, `os.environ`, the value its own
code reads for each switch, and project.json behind the folder manager (healed, schema checked).
