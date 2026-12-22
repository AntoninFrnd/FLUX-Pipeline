"""Asset folders (ADR 0097) and their name tokens.

  assets/{type}/{name}/        asset root
  assets/{type}/{name}/usd/    the asset's USD (component, ADR 0018)
{step} / {task} / ... folders come from a declared task or a publish.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from flux_naming import layout
from flux_naming.constants import ASSETS_DIR, SHOTS_DIR
from flux_naming.naming import format_token, validate_token
from flux_naming.tokens import names_of_type, shot_key, type_of_name
from flux_runtime.logs import get_logger

from flux_folders.core.ports import TokenStore

log = get_logger(__name__)


class Assets:
    """The assets of a project, through its tokens."""

    def __init__(self, tokens: TokenStore) -> None:
        self._tokens = tokens

    def create(self, project_path: Path, type_: str, asset_name: str) -> Path:
        """Create assets/{type}/{name}/ (+ usd/) and register the name token; returns the asset root.

        *type_* must be a type token of the project; *asset_name* is formatted (camelCase). ValueError (bad token,
        unknown type, name of another type) or FileExistsError (asset already there).
        """
        type_ = format_token(type_)
        name = format_token(asset_name)
        for label, value in (("type", type_), ("asset name", name)):
            error = validate_token(value)
            if error:
                raise ValueError(f"Invalid {label} {value!r}: {error}")

        tokens = self._tokens.load(project_path)
        if type_ not in tokens.get("type", []):
            raise ValueError(f"Type '{type_}' is not a type token of the project")
        known = type_of_name(tokens, name)
        if known is not None and known != type_:
            raise ValueError(f"Asset '{name}' already exists with type '{known}'")
        # Windows disks are case-insensitive: 'oldTree' and 'oldtree' would be one folder.
        names = cast("dict[str, object]", tokens.get("name", {}))
        clash: str | None = None
        for other in names:
            if other.lower() == name.lower() and other != name:
                clash = other
                break
        if clash:
            raise ValueError(f"Asset '{name}' clashes with existing asset '{clash}' (case only)")

        asset_path = layout.asset_root(project_path, type_, name)
        if asset_path.exists():
            raise FileExistsError(f"Asset '{name}' already exists at {asset_path}")
        layout.asset_usd_dir(project_path, type_, name).mkdir(parents=True, exist_ok=True)
        self._tokens.add(project_path, "name", name, type_)
        log.info("Asset created: %s", asset_path)
        return asset_path

    def heal_from_disk(self, project_path: Path) -> int:
        """Register on-disk assets / sequences / shots that have no token yet; the number of tokens added.

        Scans assets/{type}/{name} and shots/[{ep}/]{seq}/{shot} (the episode level is read when the project has ep
        tokens). Only folders whose names are valid token values are taken. Idempotent and non-destructive.
        """
        tokens = self._tokens.load(project_path)
        names = cast("dict[str, object]", tokens.setdefault("name", {}))
        seqs = cast("dict[str, object]", tokens.setdefault("seq", {}))
        shots = cast("dict[str, object]", tokens.setdefault("shot", {}))
        added = 0

        for type_dir in _subdirs(project_path / ASSETS_DIR):
            if type_dir.name not in tokens.get("type", []):
                continue
            for asset_dir in _subdirs(type_dir):
                if asset_dir.name not in names and validate_token(asset_dir.name) is None:
                    names[asset_dir.name] = type_dir.name
                    added += 1

        shots_root = project_path / SHOTS_DIR
        seq_dirs: list[tuple[str | None, Path]] = []
        if tokens.get("ep"):
            for ep_dir in _subdirs(shots_root):
                for seq_dir in _subdirs(ep_dir):
                    seq_dirs.append((ep_dir.name, seq_dir))
        else:
            for seq_dir in _subdirs(shots_root):
                seq_dirs.append((None, seq_dir))
        for ep, seq_dir in seq_dirs:
            if not seq_dir.name.isdigit():
                continue
            if seq_dir.name not in seqs:
                seqs[seq_dir.name] = ep
                added += 1
            for shot_dir in _subdirs(seq_dir):
                key = shot_key(seq_dir.name, shot_dir.name)
                if shot_dir.name.isdigit() and key not in shots:
                    shots[key] = {}
                    added += 1

        if added:
            self._tokens.save(project_path, tokens)
            log.info("Token auto-heal: added %d name/seq/shot token(s) for %s", added, project_path)
        return added

    def names(self, project_path: Path, type_: str | None = None) -> list[str]:
        """Sorted asset names, of one type when *type_* is given."""
        tokens = self._tokens.load(project_path)
        if type_:
            return names_of_type(tokens, format_token(type_))
        return sorted(cast("dict[str, object]", tokens.get("name", {})))


def _subdirs(folder: Path) -> list[Path]:
    try:
        children: list[Path] = []
        for child in folder.iterdir():
            if child.is_dir() and not child.name.startswith("."):
                children.append(child)
        return children
    except OSError:
        return []
