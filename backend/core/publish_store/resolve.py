# resolve.py - FLUX filename -> publish folder of the project.

from __future__ import annotations

from pathlib import Path

from flux_naming import layout
from flux_naming.naming import FileTokens, parse_filename, project_token
from flux_naming.tokens import type_of_name
from flux_runtime.logs import get_logger

from core.tokens_store import load_tokens

log = get_logger(__name__)


def _check_tokens(project_path: Path, parsed: FileTokens) -> str | None:
    """French reason (shown in the UI) why *parsed* does not belong to the project, else None."""
    if parsed["project"] != project_token(project_path):
        return f"Projet du nom de fichier ({parsed['project']}) different du projet {project_path.name}"

    tokens = load_tokens(project_path)
    if parsed["is_shot"]:
        if parsed["step"] not in tokens.get("step_shot", []):
            return f"Step de plan inconnu : {parsed['step']}. Ajoute-le aux tokens step_shot du projet."
        return None

    if parsed["type"] not in tokens.get("type", []):
        return f"Type inconnu : {parsed['type']}"
    if parsed["step"] not in tokens.get("step", []):
        return f"Step inconnu : {parsed['step']}"
    known = type_of_name(tokens, parsed["name"])
    if known is not None and known != parsed["type"]:
        return f"L'asset {parsed['name']} est de type {known}, pas {parsed['type']}"
    return None


def resolve_publish_path(project_path: Path, filename: str) -> Path | None:
    """Return the destination folder for *filename* inside *project_path*.

    The {variant} folder of the template, which holds vNNN/ and live/:
      asset: <project>/assets/{type}/{name}/{step}/{task}/{variant}
      shot:  <project>/shots/[{ep}/]{seq}/{shot}/{step}/{task}/{variant}
    None when *filename* is unparseable or its tokens do not belong to the project.
    """
    parsed = parse_filename(filename)
    if parsed is None:
        log.warning("Cannot parse filename: %s", filename)
        return None
    reason = _check_tokens(project_path, parsed)
    if reason:
        log.warning("Publish path refused for %s: %s", filename, reason)
        return None
    return layout.variant_dir(project_path, parsed)


def explain_unresolved_publish(project_path: Path, filename: str) -> str:
    """Human readable reason, in French for the UI, why resolve_publish_path returned None.

    Read-only: it never changes the resolution.
    """
    parsed = parse_filename(filename)
    if parsed is None:
        return f"Nom de fichier non conforme aux tokens FLUX : {filename}"
    return _check_tokens(project_path, parsed) or f"Chemin de publication introuvable pour {filename}"
