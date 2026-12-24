"""Small helpers shared by the node families (P3).

as_path: a path value as received by a node (link or resolved literal). A
portable "$FLUX/..." value (publish dest_folder, interface default) is resolved
here because it is a stored path, not a token typed in a field; a relative path
is relative to the project of the run (like v1 ``_path``).
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from flux_flows.core.ports import plugged_ports
from flux_flows.nodes.contract import NodeContext, NodeError, Value

_FLUX_HEADS = ("$FLUX/", "$FLUX\\", "${FLUX}/", "${FLUX}\\")


def as_path(ctx: NodeContext, value: Value, what: str = "chemin") -> Path:
    """The path a node received; NodeError when empty or impossible to resolve."""
    if isinstance(value, dict):
        record = cast("dict[str, object]", value)
        if record.get("path"):  # a publish record given as a path
            value = record["path"]
    text = "" if value is None else str(cast(object, value)).strip()
    if not text:
        raise NodeError(f"{what} vide")

    if text in ("$FLUX", "${FLUX}") or text.startswith(_FLUX_HEADS):
        folders = plugged_ports().folders
        try:
            return folders.expand_root(text)
        except Exception as exc:  # noqa: BLE001  <whatever the host raises is the node's message>
            raise NodeError(f"`$FLUX` ne peut pas être résolu sur ce poste : {exc}") from None

    path = Path(text)
    if not path.is_absolute():
        base = (ctx.context or {}).get("project_path")
        if not base:
            raise NodeError(f"{what} relatif `{text}` sans projet : donne un chemin absolu ou `$FLUX/...`")
        path = Path(base) / path
    return path


def as_list(value: Value, what: str = "liste") -> list[Value]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(cast("list[Value]", value))
    raise NodeError(f"{what} : liste attendue, reçu {type(cast(object, value)).__name__}")


def as_bool(value: Value, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "oui", "on"):
        return True
    if text in ("0", "false", "no", "non", "off"):
        return False
    raise NodeError(f"booléen attendu, reçu {value!r}")


def check_destructive_target(path: Path) -> Path:
    """Containment of erase / overwrite: the target is strictly inside FLUX_ROOT and is not the
    root, a top folder of the pipe or a project folder. Returns the resolved path, else NodeError."""
    root = _flux_root().resolve()
    target = Path(path).resolve()
    try:
        relative = target.relative_to(root)
    except ValueError:
        raise NodeError(f"Refus : `{path}` est hors du pipe FLUX ({root})", code="E_PATH_OUTSIDE") from None

    parts = relative.parts
    is_project_folder = len(parts) >= 1 and parts[0].upper() == "DOSSIER_PROJETS" and len(parts) < 3
    if len(parts) < 2 or is_project_folder:
        raise NodeError(f"Refus : `{path}` est un dossier racine du pipe ou d'un projet", code="E_PATH_OUTSIDE")
    return target


def in_project(ctx: NodeContext, path: Path) -> bool:
    """True when *path* is inside the run's project folder."""
    base = (ctx.context or {}).get("project_path")
    if not base:
        return False
    try:
        path.resolve().relative_to(Path(base).resolve())
        return True
    except (ValueError, OSError):
        return False


# -- project archive (action.delete mode archive) --------------------------------------


def archive_rel(ctx: NodeContext, path: Path) -> tuple[Path, str]:
    """(project root, project-relative path) of *path*; outside the run's project = NodeError."""
    project = (ctx.context or {}).get("project_path")
    if not project or not in_project(ctx, path):
        message = f"Refus : `{path}` est hors projet (archive : seulement dans le projet du flow)"
        raise NodeError(message, code="E_PATH_OUTSIDE")
    root = Path(project)
    return root, path.resolve().relative_to(root.resolve()).as_posix()


def archive_preview(ctx: NodeContext, path: Path) -> Path:
    """Where *path* would land in ARCHIVE/<date>_<ARTIST>/ (dry run: moves nothing)."""
    root, relative = archive_rel(ctx, path)
    user = (ctx.context or {}).get("user") or None
    destination = plugged_ports().archive.destination(root, relative, user)
    if destination is None:
        raise _archive_refused(relative)
    return destination


def archive_into_project(ctx: NodeContext, path: Path) -> Path:
    """Move *path* into the project ARCHIVE (through the host's archive port).

    Returns the archived path. Never erases.
    """
    root, relative = archive_rel(ctx, path)
    if not path.exists():
        raise NodeError(f"Chemin introuvable : {path}")
    archive = plugged_ports().archive
    try:
        archived = archive.archive(root, relative, (ctx.context or {}).get("user") or None)
    except ValueError:
        raise _archive_refused(relative) from None
    except FileNotFoundError:
        raise NodeError(f"Chemin introuvable : {path}") from None
    except OSError as exc:
        raise NodeError(f"Archivage : {exc}") from None
    return root / archived


def _archive_refused(relative: str) -> NodeError:
    return NodeError(f"Refus d'archiver `{relative}` (racine du projet ou dossier ARCHIVE)", code="E_PATH_OUTSIDE")


def _flux_root() -> Path:
    root = plugged_ports().folders.root()
    if root is None:
        raise NodeError("FLUX_ROOT n'est pas defini sur ce poste")
    return root
