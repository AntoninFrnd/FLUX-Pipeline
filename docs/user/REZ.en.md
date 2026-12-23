# FLUX with Rez

[Version française](REZ.md)

> Status: `package.py` has **not** been resolved or built with a real Rez (not installed).
> The `rez-*` commands below follow the Rez documentation and still need to be checked.

## 1. What Rez is

Rez is an environment manager used in studios. It installs nothing in Windows: it stores **packages** in a
folder (the *repository*), with one subfolder per name and version:

```
<repository>/flux/0.11.1/package.py
<repository>/flux/0.11.1/app/FLUX.exe ...
```

Each `package.py` states its name, its version, what it needs (`requires`) and what it changes in the
environment (`commands()`).

## 2. Resolve and environment

`rez-env flux` does three things:

1. **Resolve**: choose a version of `flux` and of everything it needs, without conflict. With no version
   number, the newest one is taken. FLUX does not lock any version.
2. **Build the environment**: run the `commands()` of each chosen package (PATH, variables).
3. **Open a shell** with this environment. When you close it, everything is gone; the machine is not changed.

Packages can be combined: `rez-env flux maya-2025` (if the studio has a `maya` package). Without opening a shell:

```powershell
rez-env flux -- flux
```

## 3. Build and install the FLUX package

The package contains the application **already built** (same content as the installer, without NSIS):
the machines that use it need neither Python nor Node.

1. Build the application: `BUILD_INSTALLER.bat`. It must leave the folder
   `out/installers/win-unpacked/` (which contains `FLUX.exe`).
2. From the root of the repository, with Rez installed and `python` available:

```powershell
rez-build --install
```

The package goes to the local Rez repository (`~/packages` by default). For the whole team:
`rez-release`, or `rez-build --install --prefix <shared repository>`.
`rez-build` creates a `build/` folder in the repository: do not commit it.

3. Check, then launch:

```powershell
rez-env flux -- flux
```

The package version is the one in `package.json` (`version`).

## 4. Environment variables

All of them are optional. **Not set or empty = usual behaviour.** They are read when the backend starts.

| Variable | Effect | Default |
|---|---|---|
| `FLUX_USER_DIR` | Folder of `config.json`, `prefs.json`, `bridge_secret.txt` (dev and installed app). | Installed app: `%APPDATA%/FluxPipeline`. Dev: root of the repository. |
| `FLUX_BRIDGE_SECRET_FILE` | File that holds the bridge secret (already existed). | `<folder above>/bridge_secret.txt` |
| `FLUX_PORT` | Backend port (already existed). See the limits. | `8765` |
| `FLUX_MAYA_EXE` | Maya executable. | automatic search |
| `FLUX_HOUDINI_EXE`, `FLUX_NUKE_EXE`, `FLUX_MARI_EXE`, `FLUX_ZBRUSH_EXE`, `FLUX_MARVELOUS_EXE`, `FLUX_PHOTOSHOP_EXE`, `FLUX_UNREAL_EXE`, `FLUX_SUBSTANCE_PAINTER_EXE`, `FLUX_SUBSTANCE_DESIGNER_EXE` | Executable of the software: replaces the search paths. | automatic search |
| `FLUX_MAYA_PORT` | First port of the Maya range (8 ports). | `7001` |
| `FLUX_SUBSTANCE_PORT` | Painter port. | `7030` |
| `FLUX_DESIGNER_PORT` | Designer port. | `7040` |
| `FLUX_MARI_PORT` | Mari port. | `7070` |

Priority for an executable: the version chosen in the project settings, then the path chosen in the FLUX
settings, then the variable, then the automatic detection (Windows registry, Epic launcher, default folders).
The project version is looked for in the chosen path and the variable, or without a variable in the detection;
if none has that version, FLUX launches nothing and says so. It also applies to the background tools (hython,
mayapy). A variable that points to a missing file is
reported once in the log and ignored. A path that comes from the variable is not saved in the settings.

The port variables must be seen by **both** FLUX and the software: launch the two from the same environment,
and reinstall the Maya bridge after a port change.

To set them for the whole team, uncomment the lines in `commands()` of `package.py`.

## 5. Known limits

* **Backend port**: the Electron interface uses a hard-coded `8765`. `FLUX_PORT` only helps a backend launched
  alone.
* **Houdini, ZBrush, Nuke, Unreal, Marvelous and Photoshop ports**: no variable on the FLUX side.
* **Outside `FLUX_USER_DIR`**: the logs (`%APPDATA%/Flux/logs`), the file `%APPDATA%/FLUX/backend_port` and
  Electron's own data stay in `%APPDATA%`.
* **Automatic update**: the interface reads `config.json` in `%APPDATA%/FluxPipeline` only. With `FLUX_USER_DIR`,
  it no longer offers an installer from `FLUX_UPDATE`. Without it, it may offer one although Rez manages the
  versions.
* **DCC plugins**: some installed bridges point to files in the application folder. With Rez this folder changes
  with each version: reinstall the bridges after an update.
* **Read-only install**: planned for the built app (its user files are outside the folder), still to be checked
  on a real share.
