# naming.py — token formatting, filename building / parsing / validation (pure, stdlib only).
#
# Convention (ADR 0097, amended by USD design D61): a value is letters and digits only, camelCase
# for several words ("oldTree"), so it is the same string in a file name, a folder, a USD prim and
# a Maya node, and a filename has fixed slots joined by '_':
#   asset: {project}_{type}_{name}_{step}_{task}_{variant}_{version}.ext
#   shot:  {project}[_ep{ep}]_sq{seq}_sh{shot}_{step}_{task}_{variant}_{version}.ext
# {version} is vNNN or "last".

from __future__ import annotations

import re
import unicodedata
from typing import Any

from .constants import (
    DEFAULT_PADDING,
    DEFAULT_VARIANT,
    EP_PADDING,
    EP_PREFIX,
    LAST_LABEL,
    SEQ_PADDING,
    SEQ_PREFIX,
    SHOT_PADDING,
    SHOT_PREFIX,
    USD_PRODUCTS,
)

# A valid token value: ASCII letters and digits, first character lowercase or a digit.
_VALUE_RE = re.compile(r"^[a-z0-9][A-Za-z0-9]*$")
_VERSION_RE = re.compile(r"^v(\d+)$")
_EP_RE = re.compile(rf"^{EP_PREFIX}(\d+)$")
_SEQ_RE = re.compile(rf"^{SEQ_PREFIX}(\d+)$")
_SHOT_RE = re.compile(rf"^{SHOT_PREFIX}(\d+)$")

# Multi-dot extensions that Path.suffix / rpartition would cut in two.
_COMPOUND_EXTS = (".bgeo.sc", ".bgeo.gz", ".geo.sc", ".geo.gz")


# ── token formatting ──────────────────────────────────────────────────────────

def format_token(raw: str) -> str:
    """Normalise *raw* into a valid token value (camelCase, letters and digits only).

    Accents dropped; any other character splits words; an all-caps word is lowercased; the
    first word starts lowercase, the next ones uppercase ("Big Rock_01" -> "bigRock01",
    "CHAR" -> "char"). Idempotent: an existing value ("oldTree") is kept as is.
    """
    nfd = unicodedata.normalize("NFD", str(raw))
    ascii_only = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    out: list[str] = []
    for word in re.split(r"[^A-Za-z0-9]+", ascii_only):
        if not word:
            continue
        if word.isupper():
            word = word.lower()
        head = word[0].upper() if out else word[0].lower()
        out.append(head + word[1:])
    return "".join(out)


def project_token(project) -> str:
    """Project slot of a file name, from the project folder (path or bare name):
    ``format_token`` of its last part ("C:/prod/My_Proj" -> "myProj")."""
    return format_token(re.split(r"[\\/]", str(project).rstrip("\\/"))[-1])


def format_version(number: int, padding: int = DEFAULT_PADDING) -> str:
    """3 -> 'v003'."""
    return f"v{str(int(number)).zfill(padding)}"


def parse_version(value: str) -> int | None:
    """'v003' -> 3; 'last' or anything else -> None."""
    m = _VERSION_RE.match(value or "")
    return int(m.group(1)) if m else None


def is_version_label(value: str) -> bool:
    """True for 'vNNN' and 'last'."""
    return value == LAST_LABEL or bool(_VERSION_RE.match(value or ""))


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

def _join(parts: list[str], extension: str) -> str:
    name = "_".join(parts)
    ext = extension.lstrip(".")
    return f"{name}.{ext.lower()}" if ext else name


def build_asset_filename(
    project: str,
    type_: str,
    name: str,
    step: str,
    task: str,
    variant: str = DEFAULT_VARIANT,
    version: str = LAST_LABEL,
    extension: str = "",
) -> str:
    """{project}_{type}_{name}_{step}_{task}_{variant}_{version}[.ext]."""
    parts = [format_token(v) for v in (project, type_, name, step, task, variant or DEFAULT_VARIANT)]
    return _join(parts + [version.lower()], extension)


def build_shot_filename(
    project: str,
    seq: str,
    shot: str,
    step: str,
    task: str,
    variant: str = DEFAULT_VARIANT,
    version: str = LAST_LABEL,
    extension: str = "",
    ep: str | None = None,
) -> str:
    """{project}[_ep{ep}]_sq{seq}_sh{shot}_{step}_{task}_{variant}_{version}[.ext]."""
    parts = [format_token(project)]
    if ep:
        parts.append(f"{EP_PREFIX}{format_token(ep)}")
    parts += [f"{SEQ_PREFIX}{format_token(seq)}", f"{SHOT_PREFIX}{format_token(shot)}"]
    parts += [format_token(v) for v in (step, task, variant or DEFAULT_VARIANT)]
    return _join(parts + [version.lower()], extension)


def build_filename(tokens: dict, extension: str = "") -> str:
    """Build an asset or shot filename from a parse_filename()-shaped dict."""
    if tokens.get("is_shot") or tokens.get("seq"):
        return build_shot_filename(
            tokens["project"], tokens["seq"], tokens["shot"], tokens["step"], tokens["task"],
            tokens.get("variant") or DEFAULT_VARIANT, tokens.get("version") or LAST_LABEL,
            extension, ep=tokens.get("ep") or None)
    return build_asset_filename(
        tokens["project"], tokens["type"], tokens["name"], tokens["step"], tokens["task"],
        tokens.get("variant") or DEFAULT_VARIANT, tokens.get("version") or LAST_LABEL, extension)


def _entity_parts(tokens: dict) -> list[str]:
    """Filename slots of an asset (type, name), a shot ([ep]sq sh) or a sequence ([ep]sq)."""
    if tokens.get("seq"):
        parts = [f"{EP_PREFIX}{format_token(tokens['ep'])}"] if tokens.get("ep") else []
        parts.append(f"{SEQ_PREFIX}{format_token(tokens['seq'])}")
        if tokens.get("shot"):
            parts.append(f"{SHOT_PREFIX}{format_token(tokens['shot'])}")
        return parts
    return [format_token(tokens["type"]), format_token(tokens["name"])]


def build_product_filename(tokens: dict, product: str, version: str = LAST_LABEL,
                           extension: str = "usda") -> str:
    """Generated USD product (ADR 0097 point 3): {project}_{entity}_{product}_{version}.ext.

    *tokens* holds project plus type/name (asset), seq/shot[/ep] (shot) or seq[/ep] (sequence).
    """
    parts = [format_token(tokens["project"])] + _entity_parts(tokens) + [format_token(product)]
    return _join(parts + [(version or LAST_LABEL).lower()], extension)


def parse_product_filename(filename: str) -> dict | None:
    """Inverse of build_product_filename: {project, type, name, ep, seq, shot, product, version,
    extension}; None when the name is not a product name (a publish name never matches)."""
    stem, ext = split_extension(filename)
    parts = stem.split("_")
    if len(parts) < 4 or any(not _VALUE_RE.match(p) for p in parts):
        return None
    if not is_version_label(parts[-1]) or parts[-2] not in USD_PRODUCTS:
        return None
    out = {"project": parts[0], "type": "", "name": "", "ep": "", "seq": "", "shot": "",
           "product": parts[-2], "version": parts[-1], "extension": ext}
    mid = parts[1:-2]
    if mid and _EP_RE.match(mid[0]):
        out["ep"] = _EP_RE.match(mid[0]).group(1)
        mid = mid[1:]
    if mid and _SEQ_RE.match(mid[0]):
        out["seq"] = _SEQ_RE.match(mid[0]).group(1)
        if len(mid) == 2 and _SHOT_RE.match(mid[1]):
            out["shot"] = _SHOT_RE.match(mid[1]).group(1)
        elif len(mid) != 1:
            return None
        return out
    if out["ep"] or len(mid) != 2:
        return None
    out["type"], out["name"] = mid
    return out


# ── filename parsing ──────────────────────────────────────────────────────────

def split_extension(filename: str) -> tuple[str, str]:
    """('a.bgeo.sc') -> ('a', 'bgeo.sc'); no extension -> (filename, '')."""
    low = filename.lower()
    for comp in _COMPOUND_EXTS:
        if low.endswith(comp) and len(filename) > len(comp):
            return filename[: -len(comp)], comp[1:]
    stem, dot, ext = filename.rpartition(".")
    return (stem, ext) if dot and stem else (filename, "")


def parse_filename(filename: str) -> dict[str, Any] | None:
    """Parse a FLUX filename (with or without extension, with or without version).

    Returns {project, type, name, ep, seq, shot, step, task, variant, version, extension,
    is_shot}; slots that do not apply are "". None when the name does not follow the convention.
    """
    stem, ext = split_extension(filename)
    parts = stem.split("_")
    if any(not _VALUE_RE.match(p) for p in parts):
        return None

    version = parts[-1] if is_version_label(parts[-1]) else ""
    core = parts[:-1] if version else parts

    out = {"project": core[0] if core else "", "type": "", "name": "", "ep": "", "seq": "",
           "shot": "", "step": "", "task": "", "variant": "", "version": version,
           "extension": ext, "is_shot": False}

    # shot: project[_epNNN]_sqNNN_shNNNN_step_task_variant
    i = 1
    ep_m = _EP_RE.match(core[i]) if len(core) > i else None
    if ep_m:
        i += 1
    seq_m = _SEQ_RE.match(core[i]) if len(core) > i else None
    shot_m = _SHOT_RE.match(core[i + 1]) if seq_m and len(core) > i + 1 else None
    if seq_m and shot_m:
        rest = core[i + 2:]
        if len(rest) != 3:
            return None
        out.update(ep=ep_m.group(1) if ep_m else "", seq=seq_m.group(1), shot=shot_m.group(1),
                   step=rest[0], task=rest[1], variant=rest[2], is_shot=True)
        return out
    if ep_m:
        return None

    # asset: project_type_name_step_task_variant
    if len(core) != 6:
        return None
    out.update(type=core[1], name=core[2], step=core[3], task=core[4], variant=core[5])
    return out


def get_base_name(filename: str) -> str:
    """Filename without version and extension ('..._main_v003.ma' -> '..._main')."""
    stem, _ = split_extension(filename)
    parts = stem.split("_")
    if parts and is_version_label(parts[-1]):
        parts = parts[:-1]
    return "_".join(parts)


def strip_version(filename: str) -> str:
    """Filename without its version slot, extension kept."""
    stem, ext = split_extension(filename)
    base = get_base_name(stem)
    return f"{base}.{ext}" if ext else base


# ── validation ────────────────────────────────────────────────────────────────

def validate_token(value: str) -> str | None:
    """Return an error message if *value* is not a valid token value, else None."""
    if not value:
        return "Token cannot be empty."
    if not _VALUE_RE.match(value):
        return (f"Token must be letters and digits only, camelCase for several words "
                f"(e.g. 'oldTree'): {value!r}")
    return None


def validate_filename(filename: str) -> str | None:
    """Return an error message if *filename* cannot be parsed, else None."""
    if parse_filename(filename) is None:
        return (
            f"Cannot parse '{filename}'. Expected: "
            "project_type_name_step_task_variant_version[.ext] or "
            "project[_epNNN]_sqNNN_shNNNN_step_task_variant_version[.ext]"
        )
    return None
