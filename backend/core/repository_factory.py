# repository_factory.py — the single place that decides the active repository.
#
# V5 wiring: features/stores never build a repository themselves; they ask here.
# get_repository() picks the backend from config ("metadata_backend"): the JSON
# file backend (default), the local SQLite backend, or the remote server backend
# (skeleton). This is the ONE point that flips local -> server; no store/feature
# is touched. Default stays "json" so nothing changes until the maintainer validates the
# migration and flips it explicitly.
#
# `locate(collection, doc_id)` maps a logical (collection, doc_id) to a file path.
# Each collection registers a resolver so the on-disk layout stays in one place.
# Resolvers matter to the JSON backend only; the SQLite / remote backends key by
# the logical (collection, doc_id) and ignore paths entirely.
# The "read_state" pilot is addressed by path (doc_id IS the companion path): a
# transitional shape that lets the store route through the repository now, with the
# path-building moved into a resolver later (Phase 1c), without changing this seam.

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from flux_core import StorageLocator
from flux_runtime.logs import get_logger

from core.constants import JSON_LOCKS, JSON_MODIF_LOG, JSON_TOKENS, JSON_USER_SETTINGS
from core.json_repository import JsonFileRepository
from core.paths import get_prefs_path, get_project_calendar_path, get_project_production_path, get_user_dir
from core.project_setup import setup_path

if TYPE_CHECKING:
    from core.doc_keys import LogicalKeyRepository
    from core.sqlite_repository import RekeyReport, SqliteRepository

# resolver(doc_id) -> Path. doc_id is None for a collection's append-only log file.
_Resolver = Callable[[str | None], Path]

_resolvers: dict[str, _Resolver] = {}


def register_collection(collection: str, resolver: _Resolver) -> None:
    """Register how a collection maps (doc_id) -> Path. One place per collection."""
    _resolvers[collection] = resolver


def _locate(collection: str, doc_id: str | None) -> Path:
    resolver = _resolvers.get(collection)
    if resolver is None:
        raise KeyError(f"No path resolver registered for collection {collection!r}")
    return resolver(doc_id)


# ── built-in collections ──────────────────────────────────────────────────────
# Paths that depend on FLUX_ROOT are resolved on each call, so a runtime paths.set_flux_root wins.

# read_state: the companion set-file is addressed by its own path, the store already computes it.
register_collection("read_state", lambda doc_id: Path(str(doc_id)))

# One JSON file per folder: doc_id is the publish folder or the project folder.
register_collection("modif_log", lambda doc_id: Path(str(doc_id)) / JSON_MODIF_LOG)
register_collection("tokens", lambda doc_id: setup_path(str(doc_id), JSON_TOKENS))
register_collection("locks", lambda doc_id: setup_path(str(doc_id), JSON_LOCKS))

# config: the single per-user prefs file, doc_id is a fixed label.
register_collection("config", lambda doc_id: get_prefs_path())

# One file per project, keyed by the project name.
register_collection("production", lambda doc_id: get_project_production_path(str(doc_id)))
register_collection("calendar", lambda doc_id: get_project_calendar_path(str(doc_id)))

# One User.json per artist, doc_id is the user name.
register_collection("user_settings", lambda doc_id: get_user_dir(str(doc_id)) / "UserSettings" / JSON_USER_SETTINGS)

# Append-only feeds and their cold archives, addressed by their own path (tests inject theirs).
# Distinct collections let a SQLite base key each feed apart.
register_collection("chat_log", lambda doc_id: Path(str(doc_id)))
register_collection("mentions_log", lambda doc_id: Path(str(doc_id)))
register_collection("activity_log", lambda doc_id: Path(str(doc_id)))
register_collection("feed_archive", lambda doc_id: Path(str(doc_id)))


_repository: JsonFileRepository | LogicalKeyRepository | None = None


def _sqlite_db_path() -> Path:
    """The configured SQLite base, or CONFIG/metadata.db (needs FLUX_ROOT)."""
    from core import paths  # noqa: PLC0415 - looked up at the call, tests patch it

    db_path = paths.get_sqlite_path()
    return db_path if db_path is not None else paths.get_config_dir() / "metadata.db"


def sqlite_refusal_reason() -> str | None:
    """Why SQLite must not be used here, or None when it is safe.

    SQLite is one local disk, one writer. Refused when the base sits in a synced or
    network folder (corruption), and when the workspace itself is shared that way:
    a local base would hide this machine's writes from the rest of the team.
    """
    from core import paths  # noqa: PLC0415 - looked up at the call, tests patch it

    reason = paths.shared_location_reason(paths.get_flux_root())
    if reason:
        return f"workspace is a {reason}"
    try:
        db_path = _sqlite_db_path()
    except RuntimeError:
        return None  # no FLUX_ROOT: let SqliteRepository fail exactly as before
    reason = paths.shared_location_reason(db_path)
    if reason:
        return f"base is in a {reason}"
    return None


def _build_repository() -> JsonFileRepository | LogicalKeyRepository:
    """Build the backend the config selects, "sqlite" and "remote" being explicit opt-ins.

    The selection is read from config.json directly (core.paths): the config store itself asks
    get_repository(), so reading it through a repository would recurse.
    """
    from core import paths  # noqa: PLC0415 - looked up at the call, tests patch it

    backend = paths.get_metadata_backend()

    if backend == "sqlite":
        reason = sqlite_refusal_reason()
        if reason is None:
            from core.doc_keys import LogicalKeyRepository  # noqa: PLC0415 - only for this backend
            from core.sqlite_repository import SqliteRepository  # noqa: PLC0415 - only for this backend

            base = SqliteRepository(_sqlite_db_path())
            rekey_logical(base)
            return LogicalKeyRepository(base)
        # Never crash the startup: fall back to the file backend and say why.
        # Export the base first (core.export_sqlite_to_json) or its writes stay hidden.
        get_logger(__name__).warning(
            "metadata_backend=sqlite refused (%s); using json. Run: python -m core.export_sqlite_to_json",
            reason,
        )

    if backend == "remote":
        from core.doc_keys import LogicalKeyRepository  # noqa: PLC0415 - only for this backend
        from core.remote_repository import RemoteRepository  # noqa: PLC0415 - only for this backend

        return LogicalKeyRepository(RemoteRepository(_remote_url()))

    # Default and explicit "json": the file backend with the registered resolvers.
    return JsonFileRepository(_locate)


def _remote_url() -> str:
    from core import paths  # noqa: PLC0415 - looked up at the call, tests patch it

    # paths is not typed yet, hence the cast
    config = cast("dict[str, Any]", paths._read_config_json())  # pyright: ignore
    return config.get("remote_url", "")


def rekey_logical(base: SqliteRepository) -> RekeyReport | None:
    """Automatic, idempotent key migration of a SQLite base: store keys -> logical keys.

    Non destructive (JSON files untouched, conflicts kept and logged). Never raises: a failure
    only logs, the stores keep working.
    """
    log = get_logger(__name__)
    rekey = getattr(base, "rekey", None)  # a backend without rekey has nothing to move
    if rekey is None:
        return None
    try:
        from core.doc_keys import to_logical  # noqa: PLC0415 - import cycle

        report: RekeyReport = rekey(to_logical)
    except Exception as exc:  # noqa: BLE001 - startup must survive a failed migration
        log.warning("Logical key migration skipped: %s", exc)
        return None
    if report["moved"]:
        log.info("Logical key migration: %d key(s) moved", len(report["moved"]))
    for collection, old, new in report["conflicts"]:
        log.warning("Logical key conflict kept as is: %s %s (target %s exists)", collection, old, new)
    return report


def on_project_identity_created() -> None:
    """A project.json was just created: move that project's keys to its project_id."""
    inner = getattr(_repository, "inner", None)
    if inner is not None:
        rekey_logical(inner)


def get_repository() -> JsonFileRepository | LogicalKeyRepository:
    """Return the process-wide active repository, chosen by config (default JSON)."""
    global _repository
    if _repository is None:
        _repository = _build_repository()
    return _repository


def reset_repository() -> None:
    """Drop the cached repository so the next get_repository() rebuilds from config.

    For tests and a possible in-app backend switch; not used on the hot path.
    """
    global _repository
    _repository = None


# ── storage frontier (big files) ──────────────────────────────────────────────
# Sibling of the metadata repository, second axis: where the heavy bytes live ("storage_backend").

_storage: StorageLocator | None = None


def _build_storage() -> StorageLocator:
    from core import paths  # noqa: PLC0415 - looked up at the call, tests patch it

    if paths.get_storage_backend() == "object":
        from core.object_storage import ObjectStorage  # noqa: PLC0415 - only for this backend

        return ObjectStorage(_remote_url())

    # Default and explicit "local": rooted at the configured root, or the projects
    # dir (root=None) so the resolved paths match the usual layout.
    from core.local_storage import LocalStorage  # noqa: PLC0415 - import cycle

    return LocalStorage(paths.get_storage_root())


def get_storage() -> StorageLocator:
    """Return the process-wide active storage locator, chosen by config (default local)."""
    global _storage
    if _storage is None:
        _storage = _build_storage()
    return _storage


def reset_storage() -> None:
    """Drop the cached storage locator so the next get_storage() rebuilds from config.

    For tests and a possible in-app backend switch; not used on the hot path.
    """
    global _storage
    _storage = None
