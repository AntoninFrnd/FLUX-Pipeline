# config.py — read/write local config.json (next to the exe).
# Contains: workspace, username, last_project, theme, dcc_paths, dcc_ports.
# One file per user-machine install — no shared state on the network drive.

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from flux_runtime.logs import get_logger

from core import paths
from core.constants import (
    THEME_DEFAULT_ACCENT,
    THEME_DEFAULT_BG,
    THEME_DEFAULT_FG,
    THEME_DEFAULT_SURFACE,
    THEME_LEGACY_DEFAULT_ACCENT,
    USERS_DIR,
)
from core.repository_factory import get_repository

log = get_logger(__name__)

# Metadata frontier (V5 Phase 1a): config is one document in the "config"
# collection. The factory resolves it to get_prefs_path(); no store here touches
# json_manager directly anymore.
_COLLECTION = "config"
_DOC = "prefs"

# ── Default config structure ──────────────────────────────────────────────────


def _defaults(name: str, workspace: str) -> dict[str, Any]:
    return {
        "workspace": workspace,
        "username": name,
        "last_project": None,
        "theme": {
            "bg": THEME_DEFAULT_BG,
            "surface": THEME_DEFAULT_SURFACE,
            "fg": THEME_DEFAULT_FG,
            "accent": THEME_DEFAULT_ACCENT,
        },
        "dcc_paths": {},
        "dcc_ports": {},
    }


# ── In-memory active user (set at startup, never written here) ────────────────

_active_user: str | None = None


# ── Internal read/write ───────────────────────────────────────────────────────


def _load() -> dict[str, Any]:
    # get() returns None for a missing file; callers expect a dict, so default to {}
    # (preserves the old read_json({} on missing) contract).
    data = get_repository().get(_COLLECTION, _DOC)
    return data if isinstance(data, dict) else {}


def _save(data: dict[str, Any]) -> None:
    ok = get_repository().set(_COLLECTION, _DOC, data)
    if not ok:
        log.warning("Could not write prefs file")


# ── Public API ────────────────────────────────────────────────────────────────


def is_first_launch() -> bool:
    """Return True only when config.json (the FILE) lacks workspace or username.

    Bootstrap keys (workspace, username) belong to config.json, never the metadata
    repository: the repository's own location depends on the workspace, so a workspace
    stored inside it can drift, and a momentarily unreadable backend (e.g. a SQLite db
    on a synced OneDrive folder that is offloaded at startup) must NOT make a configured
    install look fresh and re-prompt for the workspace. Reading the file directly keeps
    the first-launch verdict independent of the backend's availability.
    """
    return not (paths.get_flux_root() and paths.get_config_username())


def create_user(name: str, workspace: str | Path) -> None:
    """Write defaults into config.json and create user_spec/<name>/ in the workspace.

    Called once at the end of the first-launch wizard.
    Merges with any existing config.json keys so workspace/username written
    by paths.set_flux_root / paths.set_config_username are preserved.
    """
    global _active_user
    name = name.strip().upper()  # artist names are always FULL UPPERCASE
    _active_user = name

    cfg = _load()
    defaults = _defaults(name, str(workspace))
    for key, val in defaults.items():
        cfg.setdefault(key, val)
    cfg["workspace"] = str(workspace)
    cfg["username"] = name
    _save(cfg)

    user_dir = Path(workspace) / USERS_DIR / name
    user_dir.mkdir(parents=True, exist_ok=True)
    log.info("User '%s' ready — workspace=%s", name, workspace)


def set_current_user(name: str) -> None:
    """Set the active user in memory (called at startup from config.json)."""
    global _active_user
    _active_user = name
    log.debug("Active user: '%s'", name)


def get_current_user() -> str | None:
    """The active user of this process, None before startup set it."""
    return _active_user


def get(key: str, default: Any = None) -> Any:  # noqa: ANN401 - any JSON value
    """One preference, *default* when absent."""
    return _load().get(key, default)


def set(key: str, value: Any) -> None:  # noqa: ANN401 - any JSON value
    """Write one preference, keeping the others."""
    if not get_repository().update(_COLLECTION, _DOC, {key: value}):
        log.warning("Could not write prefs file")


# ── Convenience shortcuts ─────────────────────────────────────────────────────


def get_last_project() -> str | None:
    """The project open last in this workspace."""
    return get("last_project")


def set_last_project(name: str) -> None:
    """Remember the project to reopen."""
    set("last_project", name)


# Prefs that only make sense inside one workspace (FLUX_ROOT). Remembered per root so
# switching workspace forgets the other root's projects, and switching back restores them.
_ROOT_SCOPED_KEYS: tuple[str, ...] = ("last_project",)


def stash_workspace_prefs(root: str) -> None:
    """Remember the root-scoped prefs of ``root`` before leaving it."""
    cfg = _load()
    by_root = cfg.get("prefs_by_root")
    by_root = cast("dict[str, Any]", by_root) if isinstance(by_root, dict) else {}
    by_root[_root_key(root)] = {k: cfg.get(k) for k in _ROOT_SCOPED_KEYS}
    cfg["prefs_by_root"] = by_root
    _save(cfg)


def restore_workspace_prefs(root: str) -> None:
    """Apply the prefs remembered for ``root`` (empty when never visited)."""
    cfg = _load()
    by_root = cfg.get("prefs_by_root")
    if not isinstance(by_root, dict):
        return  # no per-root memory in this store (e.g. the root's own SQLite base)
    by_root = cast("dict[str, Any]", by_root)
    saved: dict[str, Any] = by_root.get(_root_key(root)) or {}
    for k in _ROOT_SCOPED_KEYS:
        cfg[k] = saved.get(k)
    _save(cfg)


def _root_key(root: str) -> str:
    return str(Path(root)).rstrip("\\/").lower()


def get_theme() -> dict[str, Any]:
    """Return the 4-color theme dict, migrating old primary/secondary keys if needed."""
    theme: dict[str, Any] = get("theme", {}) or {}
    accent = theme.get("accent", theme.get("secondary", THEME_DEFAULT_ACCENT))
    if str(accent).lower() == THEME_LEGACY_DEFAULT_ACCENT:
        accent = THEME_DEFAULT_ACCENT
    return {
        "bg": theme.get("bg", theme.get("primary", THEME_DEFAULT_BG)),
        "surface": theme.get("surface", THEME_DEFAULT_SURFACE),
        "fg": theme.get("fg", THEME_DEFAULT_FG),
        "accent": accent,
    }


def set_theme(bg: str, surface: str, fg: str, accent: str) -> None:
    """Save the four colors of the theme."""
    cfg = _load()
    cfg["theme"] = {"bg": bg, "surface": surface, "fg": fg, "accent": accent}
    _save(cfg)


# Log levels the console lets the user recolor. Anything else (e.g. critical)
# falls back to the frontend's theme-driven default.
_LOG_COLOR_LEVELS = ("debug", "info", "warning", "error")


def get_log_colors() -> dict[str, str]:
    """Return the user's console log-color overrides, keyed by level name.

    Empty when the user kept the defaults — the frontend then uses its own
    theme-aware colors, so nothing is forced here.
    """
    return _known_log_colors(get("log_colors", {}) or {})


def set_log_colors(colors: dict[str, object]) -> None:
    """Persist console log-color overrides (only known levels, non-empty strings)."""
    cfg = _load()
    cfg["log_colors"] = _known_log_colors(colors or {})
    _save(cfg)


def _known_log_colors(colors: dict[str, object]) -> dict[str, str]:
    known: dict[str, str] = {}
    for level, color in colors.items():
        if level in _LOG_COLOR_LEVELS and isinstance(color, str) and color:
            known[level] = color
    return known


def get_dcc_exe(dcc_name: str) -> str | None:
    """The executable the user chose for a software, None when unset."""
    return get("dcc_paths", {}).get(dcc_name)


def set_dcc_exe(dcc_name: str, path: str) -> None:
    """Remember the executable to launch for a software."""
    cfg = _load()
    cfg.setdefault("dcc_paths", {})[dcc_name] = path
    _save(cfg)
