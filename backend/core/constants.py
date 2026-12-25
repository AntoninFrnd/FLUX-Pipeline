# constants.py — all Flux-wide constants. No imports from other flux modules.

import os

from flux_naming.constants import (
    ASSET_TOKEN_KEYS,
    DEFAULT_ASSET_STEPS,
    DEFAULT_ASSET_TASKS,
    DEFAULT_PADDING,
    DEFAULT_SHOT_STEPS,
    DEFAULT_SHOT_TASKS,
    DEFAULT_TYPES,
    DEFAULT_VARIANT,
    EP_PADDING,
    LIVE_LABEL,
    SEQ_PADDING,
    SHOT_PADDING,
    SHOT_TOKEN_KEYS,
)

# re-exported for the callers that take these from here
__all__ = [
    "ASSET_TOKEN_KEYS",
    "DEFAULT_ASSET_STEPS",
    "DEFAULT_ASSET_TASKS",
    "DEFAULT_PADDING",
    "DEFAULT_SHOT_STEPS",
    "DEFAULT_SHOT_TASKS",
    "DEFAULT_TYPES",
    "DEFAULT_VARIANT",
    "EP_PADDING",
    "LIVE_LABEL",
    "SEQ_PADDING",
    "SHOT_PADDING",
    "SHOT_TOKEN_KEYS",
]

# ── DCC local ports ───────────────────────────────────────────────────────────
# Multi-instance (cluster C): each DCC owns a *range* of ports, not a single port,
# so several instances of the same DCC can run at once. Each instance grabs the
# first free port in its range at startup; FLUX scans the range to discover them.
# The FIRST port of each range is the legacy single-instance port (Maya 7001,
# Houdini 48884, ZBrush 9876) so a lone, not-yet-updated DCC still lands there.
# Ranges are spaced apart so no two DCCs ever overlap.
#
# (base_port, instance_count) — ports are base .. base + count - 1.
_DEFAULT_PORT_RANGES: dict[str, tuple[int, int]] = {
    "Maya": (7001, 8),  # 7001..7008
    "Nuke": (7020, 8),  # 7020..7027
    "SubstanceP": (7030, 8),  # 7030..7037
    "SubstanceD": (7040, 8),  # 7040..7047
    "Marvelous": (7050, 8),  # 7050..7057
    "Photoshop": (7060, 8),  # 7060..7067
    "Mari": (7070, 8),  # 7070..7077
    "Unreal": (7080, 8),  # 7080..7087 — FluxBridge plugin of the FLUX host project
    "Blender": (7090, 8),  # 7090..7097
    "ZBrush": (9876, 8),  # 9876..9883 — flux ZBrush bridge plugin port
    "Houdini": (48884, 8),  # 48884..48891 — flux_houdini_server HTTP port
}

# Env override of a range's base port (Rez, several FLUX setups on one machine).
# Only the DCCs whose bridge AND client both follow the value are listed. The Mari,
# Designer and Painter names are the ones their bridge scripts already read.
DCC_PORT_ENV: dict[str, str] = {
    "Maya": "FLUX_MAYA_PORT",
    "SubstanceP": "FLUX_SUBSTANCE_PORT",
    "SubstanceD": "FLUX_DESIGNER_PORT",
    "Mari": "FLUX_MARI_PORT",
    "Blender": "FLUX_BLENDER_PORT",
}


def _apply_port_env(ranges: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
    """Return *ranges* with the base ports set in the environment (bad values ignored)."""
    out = dict(ranges)
    for name, var in DCC_PORT_ENV.items():
        value = (os.environ.get(var) or "").strip()
        _, count = out[name]
        if value.isdecimal() and 0 < int(value) <= 65536 - count:
            out[name] = (int(value), count)
    return out


DCC_PORT_RANGES = _apply_port_env(_DEFAULT_PORT_RANGES)

# Legacy single-instance port map: the base port of each range. Kept so existing
# code that targets "the DCC port" (probes, default connect) keeps working; the
# instance-aware paths use DCC_PORT_RANGES / dcc_port_range() instead.
DCC_PORTS: dict[str, int] = {name: base for name, (base, _count) in DCC_PORT_RANGES.items()}


def dcc_port_range(dcc: str) -> range:
    """Return the port range for *dcc* (empty range if the DCC is unknown)."""
    spec = DCC_PORT_RANGES.get(dcc)
    if spec is None:
        return range(0)
    base, count = spec
    return range(base, base + count)


def dcc_for_port(port: int) -> str | None:
    """Reverse-map a port back to its owning DCC name, or None if out of range."""
    for name, (base, count) in DCC_PORT_RANGES.items():
        if base <= port < base + count:
            return name
    return None


# ── DCC connection status colors (hex, for QSS / QPalette) ───────────────────
DCC_COLORS: dict[str, str] = {
    "Maya": "#4169e1",  # blue
    "Houdini": "#f57c1f",  # orange
    "Nuke": "#d4b800",  # yellow
    "SubstanceP": "#2f7d4f",  # dark green
    "SubstanceD": "#7cb342",  # light green
    "ZBrush": "#7b5ea7",  # purple
    "Marvelous": "#b34141",  # red
    "Photoshop": "#00bcd4",  # cyan
    "Mari": "#c17a3a",  # amber
    "Unreal": "#d0d0d0",  # light grey
    "Blender": "#5a8fd6",  # light blue, its orange is too close to Houdini
    "disconnected": "#9a9a9a",  # grey
}

# ── Naming / token system ─────────────────────────────────────────────────────
# The token lists come from the pure naming lib, imported at the top.

# Usual tasks of the shot anim step (the default one is DEFAULT_SHOT_TASKS["anim"]).
ANIM_TASKS: tuple[str, ...] = ("blocking", "spline", "polish")

# ── USD export preset definitions ────────────────────────────────────────────
USD_PRESETS: dict[str, dict[str, str]] = {
    "GEO": {"label": "Geo", "description": "Static geometry layer (mesh, UV, normals)"},
    "RIG": {"label": "Rig", "description": "SkelRoot + joints + skin weights"},
    "ANIM": {"label": "Anim", "description": "SkelAnimation, animated joints only"},
}

# USD file naming inside assets/<class>/<name>/model/usd/
USD_FILE_PATTERNS: dict[str, str] = {
    "modelling": "modelisation_{name}.usda",
    "main": "main_modelisation_{name}.usda",
    "assembly": "{name}_usd_assembly.usda",
}

# ── System JSON filenames (all live in FLUX_ROOT/config/) ────────────────────
JSON_ACTIVITY: str = "activite.json"
JSON_CHAT: str = "teamChat.json"
JSON_MENTIONS: str = "chatMentions.json"

# Read-status side files (Phase 5): the append-only logs can't carry a mutable
# "read" flag without a global rewrite, so read-status lives in these small
# companion files (a set of read entry ids), merged in at read time.
JSON_ACTIVITY_READ: str = "activite_read.json"
JSON_MENTIONS_READ: str = "chatMentions_read.json"

# ── Hot-history rotation (Phase 3) ────────────────────────────────────────────
# The polled files (activite.json, chatMentions.json) are bounded so their
# weight never drifts over time. Rotation keeps the newest HOT_HISTORY_MAX_EVENTS
# entries (and, at rotation time, drops anything older than HOT_HISTORY_MAX_DAYS),
# moving the surplus into monthly archives under config/archive/ that the polling
# feed never reads. Rotation only fires once the file exceeds
# MAX_EVENTS + ROTATE_SLACK, so appends stay cheap and archiving is batched.
# The limits and the archive stems belong to the flux_activity brick (HistoryLimits,
# ARCHIVE_STEM_*); the archive folder is resolved here (paths.get_archive_dir).
ARCHIVE_DIRNAME: str = "archive"

# Per-project JSON filenames. They live in <project>/SETUP_DIR/ (legacy projects: at
# the root until migrated); always resolve them through core.project_setup.setup_path.
SETUP_DIR: str = "_flux_setup"  # project setup folder (locked, hidden in the Folder Manager)
KIT_DIR: str = "_pipeline"  # what a project needs to go on without FLUX (locked and hidden too)
PRODUCTION_MEDIA_DIR: str = "_production"  # Production Tab media (thumbnails), inside SETUP_DIR
JSON_TOKENS: str = "tokens.json"  # setup dir
JSON_PROJECT: str = "project.json"  # setup dir - project config + project_id
JSON_PRODUCTION: str = "production.json"  # setup dir - Production Tab store
JSON_RENDER: str = "render.json"  # setup dir - team render (Tractor) settings
JSON_CALENDAR: str = "calendar.json"  # setup dir - team calendar (commitments)
JSON_LOCKS: str = "locks.json"  # setup dir - folder lock registry
JSON_MODIF_LOG: str = "modif_logs.json"  # inside each published folder
JSON_STUDIO: str = "studio.json"  # FLUX_ROOT/config - the studio's own settings

# Per-user settings
JSON_USER_SETTINGS: str = "User.json"  # user_spec/<name>/UserSettings/User.json

# ── FLUX_ROOT marker ──────────────────────────────────────────────────────────
FLUX_MARKER_FILENAME: str = ".flux"  # presence = directory already initialised

# ── FLUX_ROOT required top-level directories ──────────────────────────────────
# Profiles and settings of the artists; their own files live in <project>/user/<ARTIST>.
USERS_DIR: str = "user_spec"
CONFIG_DIR: str = "config"
# FLUX_DOC holds the manual, next to FLUX_UPDATE (installers only).
FLUX_ROOT_DIRS: tuple[str, ...] = (USERS_DIR, "DOSSIER_PROJETS", CONFIG_DIR, "FLUX_UPDATE", "FLUX_DOC")

# ── Theme defaults ────────────────────────────────────────────────────────────
# ── 4-color theme system ──────────────────────────────────────────────────────
# bg      = darkest chrome (title bar, sidebar, status bar)
# surface = main panel content background
# fg      = foreground / text color
# accent  = highlight, active states, accent buttons

THEME_DEFAULT_BG: str = "#14141f"
THEME_DEFAULT_SURFACE: str = "#18182a"
THEME_DEFAULT_FG: str = "#d6d6d6"
# Preset key read by the front (app/src/lib/accentPresets.ts): a "#rrggbb" value is a custom color.
THEME_DEFAULT_ACCENT: str = "orange"
# Old default, stored as a hex by earlier versions: read back as the orange preset.
THEME_LEGACY_DEFAULT_ACCENT: str = "#f57c1f"

# Kept as aliases for any external code referencing old names
THEME_DEFAULT_PRIMARY: str = THEME_DEFAULT_SURFACE
THEME_DEFAULT_SECONDARY: str = THEME_DEFAULT_ACCENT

THEME_BG_PRESETS: tuple[str, ...] = (
    "#14141f",  # flux dark (default)
    "#0d1117",  # github dark
    "#1c1c1c",  # neutral dark
    "#282a36",  # dracula
    "#1a1225",  # deep purple
    "#0e1e1e",  # deep teal
    "#1e2030",  # slate night
    "#111111",  # pure black
)
THEME_SURFACE_PRESETS: tuple[str, ...] = (
    "#18182a",  # flux blue-dark (default)
    "#161b22",  # github surface
    "#232323",  # neutral surface
    "#1e1e2e",  # catppuccin
    "#1a1a28",  # flux alt
    "#21213a",  # deeper blue
    "#1e2739",  # ocean
    "#1f1f1f",  # dark grey
)
THEME_FG_PRESETS: tuple[str, ...] = (
    "#d6d6d6",  # flux grey (default)
    "#ffffff",  # pure white
    "#e2e8f0",  # blue-white
    "#cdd6f4",  # catppuccin text
    "#abb2bf",  # one dark
    "#c0caf5",  # tokyonight
    "#dce1e7",  # light grey
    "#c4c4c4",  # medium grey
)
THEME_ACCENT_PRESETS: tuple[str, ...] = (
    "#f57c1f",  # orange (default)
    "#4169e1",  # royal blue
    "#58a6ff",  # github blue
    "#3fb950",  # github green
    "#7cb342",  # light green
    "#d95f5f",  # red
    "#7b5ea7",  # purple
    "#00bcd4",  # cyan
)

# Legacy aliases
THEME_PRIMARY_PRESETS: tuple[str, ...] = THEME_SURFACE_PRESETS
THEME_SECONDARY_PRESETS: tuple[str, ...] = THEME_ACCENT_PRESETS

# ── Misc ──────────────────────────────────────────────────────────────────────
APP_NAME: str = "Flux"
APP_VERSION: str = "0.11.001"
GITHUB_REPO: str = "AntoninFrnd/FLUX-Pipeline"

SOCKET_TIMEOUT_S: float = 3.0  # seconds before connection attempt times out
CONNECT_TIMEOUT_S: float = 0.5  # localhost connect: a closed bridge port must fail fast
MONITOR_INTERVAL_MS: int = 2000  # connection monitor polling interval (ms)
CHAT_POLL_INTERVAL_MS: int = 2000  # team chat refresh interval (ms)

# Frame range set on the empty scene of a Maya / Houdini launched from FLUX (features.launcher.api).
DEFAULT_FRAME_START: int = 1001
DEFAULT_FRAME_END: int = 1050
