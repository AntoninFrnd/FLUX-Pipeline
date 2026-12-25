<p align="center">
  <img src="public/flux_logo.png" alt="FLUX logo" width="110">
</p>

<h1 align="center">FLUX: the open, modular pipeline for 3D animation and VFX teams</h1>

<p align="center">
  <b>Files named for you, publishes never overwritten, USD shots assembled for you, tracking in the same app.</b><br>
  One Windows desktop app on top of a plain folder, built from open source bricks you can use on their own.
</p>

<p align="center">
  <a href="https://github.com/AntoninFrnd/FLUX-Pipeline/actions/workflows/tests.yml"><img alt="Tests" src="https://github.com/AntoninFrnd/FLUX-Pipeline/actions/workflows/tests.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License: MPL-2.0" src="https://img.shields.io/badge/license-MPL--2.0-blue"></a>
  <img alt="Platform: Windows 10 and 11" src="https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-lightgrey">
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-3776AB">
  <img alt="Status: work in progress" src="https://img.shields.io/badge/status-work%20in%20progress-orange">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#what-you-get">What you get</a> ·
  <a href="#built-from-bricks">Bricks</a> ·
  <a href="#see-it-work">Example</a> ·
  <a href="#how-it-works">Architecture</a> ·
  <a href="#compatibility">Compatibility</a> ·
  <a href="#documentation">Docs</a> ·
  <a href="#contributing">Contributing</a>
</p>

<p align="center">
  <img src="docs/images/tour.gif" alt="Animated tour of the FLUX interface on a demo project" width="900">
</p>

> [!WARNING]
> **Work in progress, not a finished product.** FLUX is built by students and changes often. Some features are
> experimental or only partly tested, and file formats can change between versions. Keep backups, and do not rely on it
> for a production you cannot afford to lose.

## Why FLUX

Small teams often run a film on a shared folder, a spreadsheet and `hero_rig_final_v2_OK.ma`. FLUX replaces that with
naming rules, versions and a tracking board, without asking you to run a server:

* **Your project stays a normal folder**, on a local disk, a synced folder or a file server. Metadata is JSON by default.
* **Nothing you publish is overwritten.** Each publish gets its own `vNNN/` folder, and `live/` follows the newest one.
* **It is open and modular.** The pipeline is cut into small Python packages, each with a clear job. Take the whole
  app, or only the parts your pipeline is missing.

## Quick start

You need Windows 10 or 11, [Git](https://git-scm.com/), [Node.js](https://nodejs.org/) and
[Python 3.13](https://www.python.org/downloads/) as the `python` on your `PATH`.

```powershell
git clone https://github.com/AntoninFrnd/FLUX-Pipeline.git
cd FLUX-Pipeline
python -m pip install -r backend/requirements.txt
npm install
npm run dev
```

`npm run dev` opens the desktop app, which starts the Python backend for you. Then:

1. **Choose a workspace folder** and your user name.
2. **Create a project** and pick a naming template: FLUX builds the folder tree.
3. **Add assets and shots**, and open a task in your 3D software from FLUX.
4. **Publish** from inside that software. The new version is ready for the rest of the team to import.

> [!NOTE]
> `INSTALL_DEV.bat` is an all-in-one alternative for contributors. It also tries to install Docker Desktop and a local
> Kitsu container, which FLUX does not need to run. To build your own installer, see
> [BUILD.md](docs/development/BUILD.md).

## What you get

<table>
  <tr>
    <td width="50%"><img src="docs/images/production_tracking.png" alt="Production tracking: shots by department with their status"></td>
    <td width="50%"><img src="docs/images/publisher.png" alt="Publisher: versioned publish"></td>
  </tr>
  <tr>
    <td><b>Production tracking.</b> Every shot and asset by department, with statuses, casting and assignments.</td>
    <td><b>Versioned publishes.</b> <code>vNNN</code> and <code>live</code>, named from your rules.</td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/images/task_panel.png" alt="A task opened under its shot: resume, publish, import, retakes, versions and USD"></td>
  </tr>
  <tr>
    <td colspan="2"><b>One place per task.</b> Click a status and the row opens: resume the last scene, publish, import,
    read the retakes, compare versions, check the assembled USD and see it in 3D.</td>
  </tr>
  <tr>
    <td><img src="docs/images/flows_editor.png" alt="Flows: node editor for pipeline automation"></td>
    <td><img src="docs/images/file_browser.png" alt="Project browser"></td>
  </tr>
  <tr>
    <td><b>Flows.</b> Automate pipeline tasks by connecting nodes, saved as readable YAML.</td>
    <td><b>Project browser.</b> Find the files of an asset or a shot without digging in folders.</td>
  </tr>
  <tr>
    <td><img src="docs/images/home.png" alt="Home: your tasks and retakes"></td>
    <td><img src="docs/images/team_board.png" alt="Team board: notes and cards"></td>
  </tr>
  <tr>
    <td><b>Home.</b> Your tasks and retakes when you open the app.</td>
    <td><b>Team board.</b> Notes and cards shared by the project.</td>
  </tr>
  <tr>
    <td><img src="docs/images/calendar.png" alt="Calendar of the production"></td>
    <td><img src="docs/images/team_chat.png" alt="Team chat"></td>
  </tr>
  <tr>
    <td><b>Calendar.</b> The commitments of the team and the publishes of the period.</td>
    <td><b>Chat.</b> Talk about the project next to the project.</td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/images/timeline.png" alt="Timeline of the shots of a project"></td>
  </tr>
  <tr>
    <td colspan="2"><b>Timeline.</b> The shots of the film in order, with their length.</td>
  </tr>
</table>

Also inside:

* **USD assembly** of assets, sets and shots, by department layers. Any department can publish a light or an edit; the
  layer order decides who wins, and an edit outside its department is flagged, not refused.
* **3D view.** See a shot through its camera with its timeline, or turn around an asset, without opening a scene. It uses
  the `usdview` that ships with Houdini, so Houdini must be installed.
* **Work without FLUX.** A project can carry a small kit of scripts, so its files still open and publish without the app.
* **Render farm** submission through Tractor.

The interface is in French or English. The people and projects in the screenshots are demo data.

<!-- Slot for a capture of the 3D workflow, to record with Maya or Houdini open (about 10 s, 1000 px wide):
     open a task from FLUX, publish in Maya, import the new version in Houdini.
     Save it as docs/images/workflow_3d.gif, then uncomment:
<p align="center">
  <img src="docs/images/workflow_3d.gif" alt="Publish from Maya and import the new version in Houdini" width="900">
</p>
-->

## Built from bricks

This is the base of FLUX: **the app is one client of its bricks, not the owner of them.** Features are split into Python
packages under [`bricks/`](bricks/), each with its own `pyproject.toml`, README and tests. The split is still going on:
USD assembly, for example, is part of the backend for now.

* **A Python API.** Import a brick in your own tools. Bricks do not reach into the app: what they need from it is
  plugged in from outside.
* **A command line.** Most bricks have their own command, and `flux_cli.py` gathers them behind one entry.
* **An HTTP API.** The desktop app talks to a local FastAPI backend that serves the bricks.
* **On or off per project.** A [`pipe.yaml`](docs/development/PIPE_YAML.md) lists the bricks a project uses and where
  its data comes from.

| Area | Bricks |
|---|---|
| Files and publishes | `flux_naming` `flux_folders` `flux_publisher` `flux_importer` `flux_usd` |
| Automation and farm | `flux_flows` `flux_dispatcher` `flux_render` |
| Production and team | `flux_production` `flux_calendar` `flux_activity` `flux_team` `flux_notify` `flux_review` |
| People and settings | `flux_accounts` `flux_roles` `flux_settings` |
| 3D software | `flux_launcher` `flux_shelves` `flux_work` |
| Foundations | `flux_contracts` `flux_runtime` `flux_system` |

A brick installs without the app. For example, the one that finds and starts the 3D software of a machine:

```powershell
python -m pip install ./bricks/flux_runtime ./bricks/flux_launcher
flux-launcher --help
```

### Plug in your own tracker: Kitsu first

Projects, assets, shots, tasks and people go through shared interfaces (`flux_contracts`), so FLUX does not have to be
the place where they are stored. [Kitsu](https://github.com/cgwire/kitsu) is the first outside provider:

| | Kitsu integration |
|---|---|
| **Today** | Read only and experimental. A project can read its assets, shots, tasks and people from Kitsu, chosen in `pipe.yaml`. |
| **Planned** | Writing back to Kitsu from the FLUX interface. Not available yet, no date. |
| **The goal** | Keep the FLUX interface on top of the tracker your team already uses, and let others add providers the same way. |

## How it works

The interface is a React app in an Electron window. It talks to a Python backend that
Electron starts on the same machine, and that backend calls the bricks.

```mermaid
flowchart TB
    subgraph app["Desktop app"]
        electron["Electron main process"]
        ui["Interface: React + TypeScript"]
    end
    subgraph python["Python backend, local only"]
        api["FastAPI on 127.0.0.1"]
        bricks["bricks/: naming, publish, flows, render..."]
        providers["Data providers: native or Kitsu"]
        usd["USD assembly"]
        bridges["Software bridges"]
    end
    cli["Terminal: flux_cli.py"]
    dcc["Maya, Houdini, Nuke..."]
    files[("Project folder: files, USD, JSON or SQLite")]
    kitsu["Kitsu server, optional"]

    electron -- "opens" --> ui
    electron -- "starts" --> api
    ui -- "HTTP + WebSocket, token per launch" --> api
    api --> bricks
    api --> providers
    api --> usd
    api --> bridges
    cli --> bricks
    bridges <-- "local bridge" --> dcc
    bricks --> files
    usd --> files
    providers --> files
    providers -. "read only" .-> kitsu
```

Files never travel through the API: the app and the 3D software exchange paths, and the bytes stay in the project folder.

## See it work

**On disk.** Publish the same model twice, and this is what the project contains:

```
assets/props/lantern/geo/modeling/main/
├── v001/lighthouse_props_lantern_geo_modeling_main_v001.usda
├── v002/lighthouse_props_lantern_geo_modeling_main_v002.usda
├── live/lighthouse_props_lantern_geo_modeling_main_live.usda
└── modif_logs.json
```

**In Python.** The naming brick only uses the standard library, so you can try it straight from the clone:

```powershell
cd bricks/flux_naming/src
python
```

```python
>>> from flux_naming.naming import build_asset_filename, parse_filename
>>> build_asset_filename("myFilm", "char", "hero", "rig", "main", version="v003", extension="ma")
'myFilm_char_hero_rig_main_main_v003.ma'
>>> parse_filename("myFilm_char_hero_rig_main_main_v003.ma")["step"]
'rig'
```

**From a terminal.** One entry for the command lines of the bricks, once the backend requirements are installed:

```powershell
cd backend
python flux_cli.py --help
python flux_cli.py flows run --help
```

## Compatibility

| | Works with | Notes |
|---|---|---|
| **System** | Windows 10 and 11 | No macOS or Linux version. |
| **Python** (to run FLUX) | 3.13 recommended, 3.11 minimum | A regular Python, not the one shipped with a 3D application. |
| **Interface** | Electron, React, TypeScript | Installed by `npm install`. |

**3D and 2D software.** "Checked live" means a maintainer ran it inside the application. "Coded" means the bridge is there
and FLUX tests cover it without the application, but no full live check is recorded.

| Software | Status | Checked with |
|---|---|---|
| Maya | Checked live | 2024 |
| Houdini | Checked live | 22 |
| Photoshop | Bridge checked live, publish not fully checked | Version not recorded |
| Nuke, Mari, ZBrush, Unreal Engine | Coded | |
| Substance 3D Painter, Substance 3D Designer | Coded | |
| Marvelous Designer | Coded | |
| Blender, 3ds Max, Cinema 4D | No bridge | [Bridge guide](docs/user/FLOWS_BRIDGE_3DSMAX.md) (French) |

| Service | Status |
|---|---|
| Kitsu | Optional, experimental, read only |
| Tractor (Karma and RenderMan jobs) | Optional |

Using one of the coded bridges? A bug report with your software version is one of the most useful things you can send.

## Documentation

| I want to | Read |
|---|---|
| Use FLUX as an artist | The manual in the app, **Settings > Doc** (French) |
| Automate with Flows | [docs/user/flows/](docs/user/flows/) (French) |
| Choose the bricks and data source of a project | [PIPE_YAML.md](docs/development/PIPE_YAML.md) |
| Build or package FLUX | [BUILD.md](docs/development/BUILD.md) and [STRUCTURE.md](docs/development/STRUCTURE.md) |
| Understand a folder of the code | The `CONTEXT.md` or `README.md` next to the code |
| Find anything else | [docs/README.md](docs/README.md) |

The interface is available in English and French. Some labels are still only in French.

## Contributing

FLUX is young, so a first contribution is easy to place:

* **Try it and tell us what broke.** [Open an issue](https://github.com/AntoninFrnd/FLUX-Pipeline/issues/new) with the
  steps, your Windows version and your 3D software version.
* **Translate.** Several labels and most user docs exist only in French.
* **Code.** A brick is a small place to start: one job, its own README. Read [CONTRIBUTING.md](CONTRIBUTING.md), pick
  an [open issue](https://github.com/AntoninFrnd/FLUX-Pipeline/issues), and run the tests before your pull request:

```powershell
python -m pip install -r backend/requirements-dev.txt
cd backend
python tests/run_tests.py
cd ..
npm run test:js
```

Please read the [Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately, as described in
[SECURITY.md](SECURITY.md).

If FLUX is useful to you, a star helps other small teams find it.

## License

[Mozilla Public License 2.0](LICENSE). You can use FLUX freely, including inside a studio, and modify it. If you
distribute FLUX or a modified version, the FLUX files you ship must stay open under the MPL-2.0. Your own separate code
can keep its own license. Third-party components keep their own licenses, see [NOTICE](NOTICE).
