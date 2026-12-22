# backend.spec — PyInstaller spec for flux_backend.exe (FastAPI sidecar).
# Build: pyinstaller backend.spec

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules, collect_data_files

block_cipher = None

# SPECPATH est le dossier du .spec (scripts/) — ROOT est la racine du projet
ROOT = Path(SPECPATH).parent

# collect_submodules imports the package in a subprocess that only sees sys.path:
# pathex is applied later (Analysis), so without this flux_flows / features are not
# importable here and the lists below come back EMPTY, silently (no Flows nodes in the exe).
import sys
sys.path.insert(0, str(ROOT / "backend"))
import core  # puts the src folder of each brick on sys.path

# usd-core (pxr) is imported lazily by the usd_assembler feature, so PyInstaller's
# static analysis never sees it — it must be collected explicitly. collect_all
# grabs the C-extension submodules (.pyd), native libs (usd_ms.dll, tbb*.dll) AND
# the plugInfo.json plugin tree USD needs at runtime (Kind/variant/schema plugins).
# Validated frozen in isolation: a probe exe composes kind+payload+variant+refs OK.
pxr_datas, pxr_binaries, pxr_hidden = collect_all("pxr")

# OpenImageIO is imported lazily by flux_publisher.infrastructure.texture_tx (make_texture
# -> mipped/tiled .tx at publish time), so PyInstaller's static analysis never sees
# it. collect_all pulls the C-extension (.pyd), the native DLLs (OpenImageIO*.dll,
# its OCIO/PNG/JPEG/TIFF/OpenEXR deps) and the OCIO config data OIIO ships with.
oiio_datas, oiio_binaries, oiio_hidden = collect_all("OpenImageIO")

flow_node_modules = collect_submodules("flux_flows.nodes")
dispatcher_modules = collect_submodules("features.dispatcher")
# features.usd.api resolves its targets by name (the public door of the USD block).
usd_modules = [m for p in ("features.usd", "features.usd_assembler", "features.usd_export")
               for m in collect_submodules(p)]
# main.py imports every router by name from brick_table.ROUTERS (ADR 0099): same rows here.
from brick_table import ROUTERS as _BRICK_ROUTERS
router_modules = [row[1] for row in _BRICK_ROUTERS]
# The Flows registry imports the node packs of the bricks by name (node_packs.py, ADR 0100).
from node_packs import NODE_PACKS as _NODE_PACKS
# flux.exe imports each brick's CLI by name when asked (flux_cli.py, ADR 0101).
from flux_cli import BRICK_CLIS as _BRICK_CLIS
# dcc.api resolves the DCC drivers by name at call time (bricks step 5): list them explicitly
# instead of relying on a static import left somewhere else (routers/dcc.py today).
dcc_driver_modules = (
    collect_submodules("dcc.houdini.hda")
    + [f"dcc.{key}.autostart" for key in ("houdini", "maya", "nuke", "zbrush", "substance_painter",
                                          "mari", "substance_designer", "marvelous", "unreal")]
    + ["dcc.api", "dcc.houdini.client", "dcc.substance_painter.presets", "dcc.user_dirs"]
)
if not flow_node_modules or not dispatcher_modules or not usd_modules or not router_modules \
        or len(dcc_driver_modules) <= 13:
    raise SystemExit("backend.spec: flux_flows.nodes / features.dispatcher / features.usd not importable, "
                     "build aborted")

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("fastapi")
    + collect_submodules("pydantic")
    + ["uvicorn.logging", "uvicorn.loops", "uvicorn.loops.auto",
       "uvicorn.protocols.http.auto", "uvicorn.lifespan.on"]
    + pxr_hidden
    + oiio_hidden
    # The Flows node modules are imported by name (flux_flows/nodes/registry.py BUILTIN_MODULES)
    # and the dispatcher lazily from them (ADR 0067): invisible to the static analysis.
    + flow_node_modules
    + dispatcher_modules
    + usd_modules
    # The HTTP routers, mounted by name from brick_table.py.
    + router_modules
    + ["node_packs", *_NODE_PACKS]
    # The DCC drivers dcc.api loads by name.
    + dcc_driver_modules
    # core.events loads the listeners of the process by module name (event_wiring.py).
    + ["event_wiring"]
    # Discord bot Gateway (ADR 0073): imported inside a function of flux_notify/services/discord_bot.py.
    + collect_submodules("websockets")
)

# Non-Python files the backend reads next to its own modules (Path(__file__)...).
# PyInstaller only packs .py into the PYZ, so each must be listed here or the
# frozen app hits FileNotFoundError (-> bare HTTP 500): the action YAML drive every
# engine publish (Maya, Houdini, generic, texture conform, USD proxy), schema.json
# validates USD recipes, and the DCC plugin sources are copied into the softwares.
app_datas = [
    (str(ROOT / "backend/flux_actions/config/*.yml"), "flux_actions/config"),
    # Shipped v2 flows (legacy_* today, publish_<soft> from P8): a folder = copied recursively.
    (str(ROOT / "bricks/flux_flows/src/flux_flows/shipped"), "flux_flows/shipped"),
    (str(ROOT / "backend/features/usd_assembler/recipe/schema.json"),
     "features/usd_assembler/recipe"),
    (str(ROOT / "backend/dcc/houdini/flux_houdini_server.py"), "dcc/houdini"),
    (str(ROOT / "backend/dcc/mari/mari_bridge.py"), "dcc/mari"),
    # Flows P6c: dcc_side templates of the extension bridges, copied by the installer.
    (str(ROOT / "bricks/flux_flows/src/flux_flows/bridges/templates/*_server.py"),
     "flux_flows/bridges/templates"),
    # flux_render farm scripts, beside the brick's modules: the bridge run by Tractor's own Python 2.7 as a
    # subprocess (ADR 0015), the freeze at start copied into each scheduled job folder (Houdini's python).
    (str(ROOT / "bricks/flux_render/src/flux_render/farm_scripts/flux_tractor_bridge.py"),
     "flux_render/farm_scripts"),
    (str(ROOT / "bricks/flux_render/src/flux_render/farm_scripts/flux_freeze_at_start.py"),
     "flux_render/farm_scripts"),
    # Nuke's init.py / menu.py blocks import these from _internal (stdlib + nuke only).
    (str(ROOT / "backend/dcc/nuke/flux_nuke_server.py"), "dcc/nuke"),
    (str(ROOT / "backend/dcc/nuke/flux_nuke_menu.py"), "dcc/nuke"),
    (str(ROOT / "backend/dcc/substance_painter/substance_painter_bridge.py"),
     "dcc/substance_painter"),
    (str(ROOT / "backend/dcc/zbrush/zbrush_bridge_plugin.py"), "dcc/zbrush"),
    (str(ROOT / "backend/dcc/substance_designer/substance_designer_bridge.py"),
     "dcc/substance_designer"),
    (str(ROOT / "backend/dcc/marvelous/marvelous_bridge.py"), "dcc/marvelous"),
    (str(ROOT / "backend/dcc/unreal/unreal_bridge.py"), "dcc/unreal"),
]

# bricks/flux_contracts: standalone brick imported by backend/providers (ADR 0096).
# bricks/flux_naming/src: the file and token convention, imported everywhere (bricks step 7).
# bricks/flux_runtime/src: logger, JSON files, pools, host lock, aliased by backend/core (bricks step 7).
# bricks/flux_dispatcher/src: the dispatcher engine behind features.dispatcher.api (bricks step 7).
# bricks/flux_activity/src: journal, chat, mentions behind features.activity.api (bricks step 7).
# bricks/flux_launcher/src: DCC detection and launch behind features.launcher.api (bricks step 7).
# bricks/flux_production/src: planning, entity folders, archive, /ref behind features.production.api (step 7).
# bricks/flux_review/src: Keyframe Pro review player behind features.review.api (bricks step 7).
# bricks/flux_calendar/src: team calendar and its publish band behind features.calendar.api (bricks step 7).
# bricks/flux_roles/src: project roles and supervisor entry behind features.roles.api (bricks step 7).
# bricks/flux_team/src: team chat channels, attachments and mutes behind features.team.api (bricks step 7).
# bricks/flux_accounts/src: artist accounts, passwords, aliases and local identity behind features.accounts.api (bricks step 7).
# bricks/flux_settings/src: machine switches and project.json settings behind features.settings.api (bricks step 7).
# bricks/flux_system/src: disk page, manuals, Flows manual and uninstall cleanup behind features.system.api (bricks step 7).
# bricks/flux_publisher/src: publish orchestration, destination preview, notes, .tx conform behind features.publisher.api (bricks step 7).
# bricks/flux_importer/src: entity -> file to load, file browser, import updates behind features.importer.api (step 7).
# bricks/flux_shelves/src: DCC shelves, HDAs and UI files behind features.shelf_manager.api (bricks step 7).
# bricks/flux_houdini_work/src: FLUX Work versions, autosave, backup cleaner behind features.houdini_work.api (step 7).
# bricks/flux_folders/src: project folders, project.json, presets, render scenes behind features.folder_manager.api.
# bricks/flux_render/src: Tractor jobs, bridge, farm Shares, render settings, freeze behind features.render.api (step 7).
# bricks/flux_flows/src: the flow engine, its nodes and shipped flows, its routes and server (bricks step 7).
# bricks/flux_notify/src: notify settings, send queue, Discord bots and headless bot behind features.notify.api.
pathex = [str(ROOT / "backend"), str(ROOT / "bricks" / "flux_contracts"), str(ROOT / "bricks" / "flux_naming" / "src"),
          str(ROOT / "bricks" / "flux_runtime" / "src"), str(ROOT / "bricks" / "flux_dispatcher" / "src"),
          str(ROOT / "bricks" / "flux_activity" / "src"), str(ROOT / "bricks" / "flux_launcher" / "src"),
          str(ROOT / "bricks" / "flux_production" / "src"), str(ROOT / "bricks" / "flux_review" / "src"),
          str(ROOT / "bricks" / "flux_calendar" / "src"), str(ROOT / "bricks" / "flux_roles" / "src"),
          str(ROOT / "bricks" / "flux_team" / "src"), str(ROOT / "bricks" / "flux_accounts" / "src"),
          str(ROOT / "bricks" / "flux_settings" / "src"), str(ROOT / "bricks" / "flux_system" / "src"),
          str(ROOT / "bricks" / "flux_publisher" / "src"),
          str(ROOT / "bricks" / "flux_importer" / "src"),
          str(ROOT / "bricks" / "flux_shelves" / "src"),
          str(ROOT / "bricks" / "flux_houdini_work" / "src"),
          str(ROOT / "bricks" / "flux_folders" / "src"),
          str(ROOT / "bricks" / "flux_render" / "src"),
          str(ROOT / "bricks" / "flux_notify" / "src"),
          str(ROOT / "bricks" / "flux_flows" / "src")]

a = Analysis(
    [str(ROOT / "backend/main.py")],
    pathex=pathex,
    binaries=pxr_binaries + oiio_binaries,
    datas=[
        (str(ROOT / "backend/resources"), "resources"),
    ] + app_datas + pxr_datas + oiio_datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=["PySide6", "PyQt5", "tkinter"],
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="flux_backend",
    debug=False,
    strip=False,
    upx=False,
    console=False,   # no console window in production (logs go to %APPDATA%/FLUX/logs)
)

# flux.exe, the console CLI (ADR 0101): its own Analysis, since one Analysis with two scripts runs both
# in each EXE (build test, 2026-12-14). Same paths and hidden imports; the shared COLLECT keeps pxr /
# OpenImageIO and the datas of `a` once in _internal, each EXE carries only its small PYZ.
cli = Analysis(
    [str(ROOT / "backend/flux_cli.py")],
    pathex=pathex,
    hiddenimports=hidden + list(_BRICK_CLIS.values()),
    hookspath=[],
    runtime_hooks=[],
    excludes=["PySide6", "PyQt5", "tkinter"],
    cipher=block_cipher,
    noarchive=False,
)

cli_pyz = PYZ(cli.pure, cli.zipped_data, cipher=block_cipher)

cli_exe = EXE(
    cli_pyz,
    cli.scripts,
    [],
    exclude_binaries=True,
    name="flux",
    debug=False,
    strip=False,
    upx=False,
    console=True,    # a command line answers in its console
)

coll = COLLECT(
    exe,
    cli_exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    cli.binaries,
    cli.zipfiles,
    cli.datas,
    strip=False,
    upx=False,
    name="flux_backend",
)
