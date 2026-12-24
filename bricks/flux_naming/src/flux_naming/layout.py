# layout.py — project folder template, pure path building, no I/O.
#
#   asset: {root}/assets/{type}/{name}/{step}/{task}/{variant}/{version}/<filename>
#          {root}/assets/{type}/{name}/usd/
#   shot:  {root}/shots/[{ep}/]{seq}/{shot}/{step}/{task}/{variant}/{version}/<filename>
# {version} is vNNN or "live"; {root} is the project folder, whose name is the project token.

from __future__ import annotations

from pathlib import Path

from .constants import ASSETS_DIR, DECOR_TYPE, DEFAULT_VARIANT, LIVE_LABEL, SHOTS_DIR, USD_DIR
from .naming import FileTokens, build_filename, build_product_filename, format_token


def asset_root(root: Path, type_: str, name: str) -> Path:
    """{root}/assets/{type}/{name}."""
    return Path(root) / ASSETS_DIR / type_ / name


def asset_usd_dir(root: Path, type_: str, name: str) -> Path:
    """{root}/assets/{type}/{name}/usd."""
    return asset_root(root, type_, name) / USD_DIR


def shot_root(root: Path, seq: str, shot: str, ep: str | None = None) -> Path:
    """{root}/shots/[{ep}/]{seq}/{shot}."""
    return seq_root(root, seq, ep) / shot


def seq_root(root: Path, seq: str, ep: str | None = None) -> Path:
    """{root}/shots/[{ep}/]{seq}."""
    shots = Path(root) / SHOTS_DIR
    if ep:
        return shots / ep / seq
    return shots / seq


def entity_root(root: Path, tokens: FileTokens) -> Path:
    """Asset or shot root for a parse_filename()-shaped dict."""
    if tokens.get("is_shot") or tokens.get("seq"):
        return shot_root(root, tokens["seq"], tokens["shot"], tokens.get("ep") or None)
    return asset_root(root, tokens["type"], tokens["name"])


def variant_dir(root: Path, tokens: FileTokens) -> Path:
    """.../{step}/{task}/{variant}: the folder that holds the vNNN/ and live/ folders."""
    variant = tokens.get("variant") or DEFAULT_VARIANT
    return entity_root(root, tokens) / tokens["step"] / tokens["task"] / variant


def version_dir(root: Path, tokens: FileTokens, version: str | None = None) -> Path:
    """.../{variant}/{version}; *version* overrides tokens['version'] (default 'live')."""
    return variant_dir(root, tokens) / (version or tokens.get("version") or LIVE_LABEL)


def live_dir(root: Path, tokens: FileTokens) -> Path:
    """.../{variant}/live."""
    return variant_dir(root, tokens) / LIVE_LABEL


def file_path(root: Path, tokens: FileTokens, extension: str = "", version: str | None = None) -> Path:
    """Full path of a published file: version folder + file name with the same version."""
    file_tokens = dict(tokens)
    file_tokens["version"] = version or file_tokens.get("version") or LIVE_LABEL
    file_name = build_filename(file_tokens, extension or file_tokens.get("extension", ""))
    return version_dir(root, file_tokens) / file_name


# ── generated USD products ─────────────────────────────────
#   {entity}/usd/{product}/{vNNN|live}/{project}_{entity}_{product}_{version}.usda
# entity = asset root, shot root, or sequence root (tokens without "shot").


def entity_usd_dir(root: Path, tokens: FileTokens) -> Path:
    """{entity}/usd for an asset ({type, name}), a shot ({seq, shot[, ep]}) or a sequence ({seq[, ep]})."""
    if not tokens.get("seq"):
        return asset_usd_dir(root, tokens["type"], tokens["name"])

    ep = tokens.get("ep") or None
    if tokens.get("shot"):
        return shot_root(root, tokens["seq"], tokens["shot"], ep) / USD_DIR
    return seq_root(root, tokens["seq"], ep) / USD_DIR


def usd_entry_file(root: Path, tokens: FileTokens) -> Path:
    """The assembled USD to open: `usd/asset_hero.usda`, `usd/set_forest.usda` or `usd/shot_010_0020.usda`.

    It has no version of its own, so its path never changes.
    """
    if tokens.get("seq"):
        slots = ["shot", tokens.get("ep"), tokens["seq"], tokens["shot"]]
    else:
        slots = ["set" if tokens["type"] == DECOR_TYPE else "asset", tokens["name"]]
    stem = "_".join(format_token(slot) for slot in slots if slot)
    return entity_usd_dir(root, tokens) / f"{stem}.usda"


def product_dir(root: Path, tokens: FileTokens, product: str) -> Path:
    """{entity}/usd/{product}: the folder that holds the product's vNNN/ and live/ folders."""
    return entity_usd_dir(root, tokens) / product


def product_version_dir(root: Path, tokens: FileTokens, product: str, version: str | None = None) -> Path:
    """{entity}/usd/{product}/{version} (default 'live')."""
    return product_dir(root, tokens, product) / (version or LIVE_LABEL)


def product_file(
    root: Path,
    tokens: FileTokens,
    product: str,
    version: str | None = None,
    extension: str = "usda",
) -> Path:
    """Full path of a product layer; the live/ file is the pointer layer to the active version."""
    label = version or LIVE_LABEL
    file_name = build_product_filename(tokens, product, label, extension)
    return product_version_dir(root, tokens, product, label) / file_name


def rel_posix(root: Path, path: Path) -> str:
    """Forward-slash path of *path* relative to *root*."""
    return Path(path).relative_to(Path(root)).as_posix()
