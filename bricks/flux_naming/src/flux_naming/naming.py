# naming.py — token formatting, filename building / parsing / validation (pure, stdlib only).
#
# Convention: a value is letters and digits only, camelCase
# for several words ("oldTree"), so it is the same string in a file name, a folder, a USD prim and
# a Maya node, and a filename has fixed slots joined by '_':
#   asset: {project}_{type}_{name}_{step}_{task}_{variant}_{version}.ext
#   shot:  {project}[_ep{ep}]_sq{seq}_sh{shot}_{step}_{task}_{variant}_{version}.ext
# {version} is vNNN or "live".

from __future__ import annotations

import re
import unicodedata
from typing import Any

from .constants import (
    DEFAULT_PADDING,
    DEFAULT_VARIANT,
    EP_PADDING,
    EP_PREFIX,
    LIVE_LABEL,
    SEQ_PADDING,
    SEQ_PREFIX,
    SHOT_PADDING,
    SHOT_PREFIX,
    USD_PRODUCTS,
)

# The slots of one file name: parse_filename() output, or what a caller fills to build one.
FileTokens = dict[str, Any]

# A valid token value: ASCII letters and digits, first character lowercase or a digit.
VALUE_PATTERN = re.compile(r"^[a-z0-9][A-Za-z0-9]*$")
WORK_VERSION_PATTERN = re.compile(r"w\d+", re.IGNORECASE)
VERSION_PATTERN = re.compile(r"^v(\d+)$")
EP_PATTERN = re.compile(rf"^{EP_PREFIX}(\d+)$")
SEQ_PATTERN = re.compile(rf"^{SEQ_PREFIX}(\d+)$")
SHOT_PATTERN = re.compile(rf"^{SHOT_PREFIX}(\d+)$")

# Multi-dot extensions that Path.suffix / rpartition would cut in two.
COMPOUND_EXTENSIONS = (".bgeo.sc", ".bgeo.gz", ".geo.sc", ".geo.gz")

# Number of slots between the project and the version in an asset name: type name step task variant.
ASSET_SLOT_COUNT = 6
# Slots after the shot slot: step task variant.
SHOT_TAIL_SLOT_COUNT = 3
# Fewest parts of a product name: project, one entity slot, product, version.
PRODUCT_MIN_PARTS = 4


# ── token formatting ──────────────────────────────────────────────────────────


def format_token(raw: str) -> str:
    """Normalise *raw* into a valid token value (camelCase, letters and digits only).

    Accents dropped; any other character splits words; an all-caps word is lowercased; the
    first word starts lowercase, the next ones uppercase ("Big Rock_01" -> "bigRock01",
    "CHAR" -> "char"). Idempotent: an existing value ("oldTree") is kept as is.
    """
    decomposed = unicodedata.normalize("NFD", str(raw))
    # NFD splits an accented letter into the letter and its mark (category Mn): drop the marks.
    ascii_only = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")

    words: list[str] = []
    for word in re.split(r"[^A-Za-z0-9]+", ascii_only):
        if not word:
            continue
        if word.isupper():
            word = word.lower()
        head = word[0].upper() if words else word[0].lower()
        words.append(head + word[1:])
    return "".join(words)


def project_token(project: object) -> str:
    """Project slot of a file name, from the project folder (path or bare name).

    It is format_token of the folder's last part ("C:/prod/My_Proj" -> "myProj").
    """
    folder_name = re.split(r"[\\/]", str(project).rstrip("\\/"))[-1]
    return format_token(folder_name)


def format_version(number: int, padding: int = DEFAULT_PADDING) -> str:
    """Version label of *number*: 3 -> 'v003'."""
    return f"v{str(int(number)).zfill(padding)}"


def parse_version(value: str) -> int | None:
    """Number of a version label: 'v003' -> 3; 'live' or anything else -> None."""
    match = VERSION_PATTERN.match(value or "")
    if match is None:
        return None
    return int(match.group(1))


def is_version_label(value: str) -> bool:
    """True for 'vNNN' and 'live'."""
    return value == LIVE_LABEL or VERSION_PATTERN.match(value or "") is not None


def format_ep(number: int | str, padding: int = EP_PADDING) -> str:
    """Bare episode number used as folder and token value: 10 -> '010'."""
    return str(int(number)).zfill(padding)


def format_seq(number: int | str, padding: int = SEQ_PADDING) -> str:
    """Bare sequence number: 10 -> '010'."""
    return str(int(number)).zfill(padding)


def format_shot(number: int | str, padding: int = SHOT_PADDING) -> str:
    """Bare shot number: 20 -> '0020'."""
    return str(int(number)).zfill(padding)


# ── filename building ─────────────────────────────────────────────────────────


def build_asset_filename(
    project: str,
    type_: str,
    name: str,
    step: str,
    task: str,
    variant: str = DEFAULT_VARIANT,
    version: str = LIVE_LABEL,
    extension: str = "",
) -> str:
    """Asset file name: {project}_{type}_{name}_{step}_{task}_{variant}_{version}[.ext]."""
    slots = [project, type_, name, step, task, variant or DEFAULT_VARIANT]
    parts = [format_token(slot) for slot in slots]
    parts.append(version.lower())
    return _join(parts, extension)


def build_shot_filename(
    project: str,
    seq: str,
    shot: str,
    step: str,
    task: str,
    variant: str = DEFAULT_VARIANT,
    version: str = LIVE_LABEL,
    extension: str = "",
    ep: str | None = None,
) -> str:
    """Shot file name: {project}[_ep{ep}]_sq{seq}_sh{shot}_{step}_{task}_{variant}_{version}[.ext]."""
    parts = [format_token(project)]
    if ep:
        parts.append(f"{EP_PREFIX}{format_token(ep)}")
    parts.append(f"{SEQ_PREFIX}{format_token(seq)}")
    parts.append(f"{SHOT_PREFIX}{format_token(shot)}")
    for slot in (step, task, variant or DEFAULT_VARIANT):
        parts.append(format_token(slot))
    parts.append(version.lower())
    return _join(parts, extension)


def build_filename(tokens: FileTokens, extension: str = "") -> str:
    """Build an asset or shot file name from a parse_filename()-shaped dict."""
    variant = tokens.get("variant") or DEFAULT_VARIANT
    version = tokens.get("version") or LIVE_LABEL

    if tokens.get("is_shot") or tokens.get("seq"):
        return build_shot_filename(
            tokens["project"],
            tokens["seq"],
            tokens["shot"],
            tokens["step"],
            tokens["task"],
            variant,
            version,
            extension,
            ep=tokens.get("ep") or None,
        )
    return build_asset_filename(
        tokens["project"],
        tokens["type"],
        tokens["name"],
        tokens["step"],
        tokens["task"],
        variant,
        version,
        extension,
    )


def build_product_filename(
    tokens: FileTokens,
    product: str,
    version: str = LIVE_LABEL,
    extension: str = "usda",
) -> str:
    """Generated USD product: {project}_{entity}_{product}_{version}.ext.

    *tokens* holds project plus type/name (asset), seq/shot[/ep] (shot) or seq[/ep] (sequence).
    """
    parts = [format_token(tokens["project"])]
    parts += _entity_parts(tokens)
    parts.append(format_token(product))
    parts.append((version or LIVE_LABEL).lower())
    return _join(parts, extension)


def _join(parts: list[str], extension: str) -> str:
    name = "_".join(parts)
    bare_extension = extension.lstrip(".")
    if not bare_extension:
        return name
    return f"{name}.{bare_extension.lower()}"


def _entity_parts(tokens: FileTokens) -> list[str]:
    """File name slots of an asset (type, name), a shot ([ep]sq sh) or a sequence ([ep]sq)."""
    if not tokens.get("seq"):
        return [format_token(tokens["type"]), format_token(tokens["name"])]

    parts: list[str] = []
    if tokens.get("ep"):
        parts.append(f"{EP_PREFIX}{format_token(tokens['ep'])}")
    parts.append(f"{SEQ_PREFIX}{format_token(tokens['seq'])}")
    if tokens.get("shot"):
        parts.append(f"{SHOT_PREFIX}{format_token(tokens['shot'])}")
    return parts


# ── filename parsing ──────────────────────────────────────────────────────────


def split_extension(filename: str) -> tuple[str, str]:
    """Split a file name in stem and extension: 'a.bgeo.sc' -> ('a', 'bgeo.sc'); none -> (filename, '')."""
    lowered = filename.lower()
    for compound in COMPOUND_EXTENSIONS:
        if lowered.endswith(compound) and len(filename) > len(compound):
            return filename[: -len(compound)], compound[1:]

    stem, dot, extension = filename.rpartition(".")
    if dot and stem:
        return stem, extension
    return filename, ""


def parse_filename(filename: str) -> FileTokens | None:
    """Parse a FLUX file name (with or without extension, with or without version).

    Returns {project, type, name, ep, seq, shot, step, task, variant, version, extension,
    is_shot}; slots that do not apply are "". None when the name does not follow the convention.
    """
    stem, extension = split_extension(filename)
    parts = stem.split("_")
    if not _all_valid_values(parts):
        return None

    version = parts[-1] if is_version_label(parts[-1]) else ""
    slots = parts[:-1] if version else parts
    result: FileTokens = {
        "project": slots[0] if slots else "",
        "type": "",
        "name": "",
        "ep": "",
        "seq": "",
        "shot": "",
        "step": "",
        "task": "",
        "variant": "",
        "version": version,
        "extension": extension,
        "is_shot": False,
    }

    # Shot: project[_epNNN]_sqNNN_shNNNN_step_task_variant. The episode slot is optional.
    index = 1
    ep_match = EP_PATTERN.match(slots[index]) if len(slots) > index else None
    if ep_match is not None:
        index += 1
    seq_match = SEQ_PATTERN.match(slots[index]) if len(slots) > index else None
    shot_match = None
    if seq_match is not None and len(slots) > index + 1:
        shot_match = SHOT_PATTERN.match(slots[index + 1])

    if seq_match is not None and shot_match is not None:
        tail = slots[index + 2 :]
        if len(tail) != SHOT_TAIL_SLOT_COUNT:
            return None
        result.update(
            ep=ep_match.group(1) if ep_match is not None else "",
            seq=seq_match.group(1),
            shot=shot_match.group(1),
            step=tail[0],
            task=tail[1],
            variant=tail[2],
            is_shot=True,
        )
        return result

    # An episode slot without a sequence and a shot is neither a shot nor an asset.
    if ep_match is not None:
        return None

    # Asset: project_type_name_step_task_variant.
    if len(slots) != ASSET_SLOT_COUNT:
        return None
    result.update(type=slots[1], name=slots[2], step=slots[3], task=slots[4], variant=slots[5])
    return result


def parse_published_filename(filename: str) -> FileTokens | None:
    """parse_filename() for a file of a published version, which may end with the element of the shot it is for.

    `..._anim_blocking_main_v001_hero01.usd` gives the slots of `..._anim_blocking_main_v001.usd`.
    """
    stem, extension = split_extension(filename)
    base, _, _element = stem.rpartition("_")
    if is_version_label(base.rpartition("_")[2]):
        return parse_filename(f"{base}.{extension}" if extension else base)
    return parse_filename(filename)


def parse_product_filename(filename: str) -> FileTokens | None:
    """Inverse of build_product_filename.

    Returns {project, type, name, ep, seq, shot, product, version, extension}; None when the
    name is not a product name (a publish name never matches).
    """
    stem, extension = split_extension(filename)
    parts = stem.split("_")
    if len(parts) < PRODUCT_MIN_PARTS or not _all_valid_values(parts):
        return None
    if not is_version_label(parts[-1]) or parts[-2] not in USD_PRODUCTS:
        return None

    result: FileTokens = {
        "project": parts[0],
        "type": "",
        "name": "",
        "ep": "",
        "seq": "",
        "shot": "",
        "product": parts[-2],
        "version": parts[-1],
        "extension": extension,
    }
    entity = parts[1:-2]

    ep_match = EP_PATTERN.match(entity[0]) if entity else None
    if ep_match is not None:
        result["ep"] = ep_match.group(1)
        entity = entity[1:]

    # Sequence (one slot) or shot (sequence + shot slots).
    seq_match = SEQ_PATTERN.match(entity[0]) if entity else None
    if seq_match is not None:
        result["seq"] = seq_match.group(1)
        shot_match = SHOT_PATTERN.match(entity[1]) if len(entity) == 2 else None
        if shot_match is not None:
            result["shot"] = shot_match.group(1)
        elif len(entity) != 1:
            return None
        return result

    # Asset: type and name, never with an episode.
    if result["ep"] or len(entity) != 2:
        return None
    result["type"], result["name"] = entity
    return result


def _all_valid_values(parts: list[str]) -> bool:
    return all(VALUE_PATTERN.match(part) for part in parts)


def get_base_name(filename: str) -> str:
    """File name without version and extension ('..._main_v003.ma' -> '..._main')."""
    stem, _ = split_extension(filename)
    parts = stem.split("_")
    if parts and is_version_label(parts[-1]):
        parts = parts[:-1]
    return "_".join(parts)


def strip_version(filename: str) -> str:
    """File name without its version slot, extension kept."""
    stem, extension = split_extension(filename)
    base = get_base_name(stem)
    if extension:
        return f"{base}.{extension}"
    return base


# ── validation ────────────────────────────────────────────────────────────────


def validate_token(value: str) -> str | None:
    """Return an error message if *value* is not a valid token value, else None."""
    if not value:
        return "Token cannot be empty."
    if not VALUE_PATTERN.match(value):
        return f"Token must be letters and digits only, camelCase for several words (e.g. 'oldTree'): {value!r}"
    return None


def is_reserved_name(name: str, reserved: frozenset[str]) -> bool:
    """True for a name FLUX keeps for itself: *reserved*, a published version or a work version."""
    lowered = name.lower()
    return lowered in reserved or is_version_label(lowered) or WORK_VERSION_PATTERN.fullmatch(name) is not None


def is_token_folder(name: str, reserved: frozenset[str]) -> bool:
    """True when a folder found on disk can be a step, a task or a variant: a valid value FLUX does not reserve."""
    return validate_token(name) is None and not is_reserved_name(name, reserved)


def validate_filename(filename: str) -> str | None:
    """Return an error message if *filename* cannot be parsed, else None."""
    if parse_filename(filename) is None:
        return (
            f"Cannot parse '{filename}'. Expected: "
            "project_type_name_step_task_variant_version[.ext] or "
            "project[_epNNN]_sqNNN_shNNNN_step_task_variant_version[.ext]"
        )
    return None
