"""Bridges of softs FLUX does not ship, added without rebuilding the exe
(01_ARCHITECTURE §12 "Bridge d'extension", 00_LOGIQUE n°18). P6c.

  config/extensions/bridges/<soft>/
    bridge.yml     the manifest below (strict: an unknown key is an error)
    dcc_side/      the script the soft runs (from bridges/templates/, adapted by the team)
    flows/         optional session.flow.yml / publish.flow.yml (else the templates)

bridge.yml: {soft, label, icon, prefix, exe_hints, port_range: [base, count], transport,
mailbox?, install: {target, files}}. A broken bridge is reported alone (``errors``), the
others load. A soft id, prefix or port range already taken (shipped softs, reserved
prefixes, DCC_PORT_RANGES, another extension) is refused with the reason.
The script run by the soft executes the code FLUX sends: same trust as the team's Python
nodes (00_LOGIQUE §13), bound to 127.0.0.1 only.
"""

from __future__ import annotations

import glob
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from flux_flows.core.ports import plugged_ports

SOFT_RE = re.compile(r"^[a-z][a-z0-9_]{1,20}$")
PREFIX_RE = re.compile(r"^[a-z]{2,4}$")
MAILBOX_RE = re.compile(r"^[A-Za-z0-9_.-]{3,64}$")
MIN_PORT = 7100  # proposition 01 §12: extension ranges start here by default
MAX_PORTS = 16
MANIFEST = "bridge.yml"
RESCAN_S = 2.0


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InstallSpec(_Strict):
    target: str  # folder of the soft that loads the script (~, %VAR%, $VAR expanded; {exe_dir})
    files: list[str]  # files of dcc_side/ copied there

    @field_validator("files")
    @classmethod
    def _files(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("install.files vide")
        for name in value:
            parts = Path(name.replace("\\", "/")).parts
            if not name or Path(name).is_absolute() or ".." in parts or name.startswith(("/", "\\")):
                raise ValueError(f"install.files : `{name}` doit etre un chemin relatif dans dcc_side/")
        return value


class BridgeManifest(_Strict):
    soft: str
    label: str
    icon: str = "Plug"
    prefix: str
    exe_hints: list[str] = []
    port_range: tuple[int, int] = (MIN_PORT, 8)
    transport: Literal["tcp_json", "file_mailbox", "http"]
    mailbox: str | None = None
    install: InstallSpec

    @field_validator("soft")
    @classmethod
    def _soft(cls, value: str) -> str:
        if not SOFT_RE.match(value):
            raise ValueError("soft : minuscules, chiffres, _ (2 a 21 caracteres, commence par une lettre)")
        return value

    @field_validator("prefix")
    @classmethod
    def _prefix(cls, value: str) -> str:
        if not PREFIX_RE.match(value):
            raise ValueError("prefix : 2 a 4 lettres minuscules")
        return value

    @field_validator("port_range")
    @classmethod
    def _ports(cls, value: tuple[int, int]) -> tuple[int, int]:
        base, count = value
        if not 1024 <= base <= 65000 or not 1 <= count <= MAX_PORTS:
            raise ValueError(f"port_range : [base 1024..65000, nombre 1..{MAX_PORTS}]")
        return value

    @field_validator("mailbox")
    @classmethod
    def _mailbox(cls, value: str | None) -> str | None:
        if value is not None and not MAILBOX_RE.match(value):
            raise ValueError("mailbox : nom de dossier simple (lettres, chiffres, _ . -)")
        return value

    @model_validator(mode="after")
    def _check(self) -> BridgeManifest:
        if self.transport == "file_mailbox" and not self.mailbox:
            self.mailbox = f"flux_{self.soft}_bridge"
        return self

    @property
    def ports(self) -> range:
        return range(self.port_range[0], self.port_range[0] + self.port_range[1])


class Extension:
    """One folder of config/extensions/bridges, valid or not."""

    def __init__(self, soft: str, folder: Path, manifest: BridgeManifest | None, errors: list[str]) -> None:
        self.soft, self.folder, self.manifest, self.errors = soft, folder, manifest, list(errors)

    @property
    def ok(self) -> bool:
        return self.manifest is not None and not self.errors

    def to_dict(self) -> dict[str, Any]:
        manifest = self.manifest
        return {
            "soft": self.soft,
            "folder": str(self.folder),
            "ok": self.ok,
            "errors": self.errors,
            "manifest": manifest.model_dump() if manifest else None,
        }


@dataclass
class _Scan:
    """The last read of one bridges folder."""

    root: str | None = None
    signature: tuple[tuple[str, int, int], ...] | None = None
    found: tuple[Extension, ...] = ()
    at: float = 0.0


_LOCK = threading.Lock()
_cache = _Scan()


def load_all(root: Path | None = None) -> list[Extension]:
    """Every extension bridge, valid or not (errors isolated per bridge).

    Cached by mtime and re-scanned at most every RESCAN_S: the folder sits on the share.
    """
    global _cache
    root = root if root is not None else bridges_dir()
    if root is None or not root.is_dir():
        return []

    with _LOCK:
        if _cache.root == str(root) and time.monotonic() - _cache.at < RESCAN_S:
            return list(_cache.found)

    signature = _signature(root)
    with _LOCK:
        if _cache.root == str(root) and signature == _cache.signature:
            _cache.at = time.monotonic()
            return list(_cache.found)

    found = _read_folders(root)
    _validate_all(found)
    with _LOCK:
        _cache = _Scan(str(root), signature, tuple(found), time.monotonic())
    return found


def reset_cache() -> None:
    global _cache
    with _LOCK:
        _cache = _Scan()


def get(soft: str) -> Extension | None:
    """The VALID extension bridge *soft*, else None."""
    for ext in load_all():
        if ext.soft == soft and ext.ok:
            return ext
    return None


def find_exe(ext: Extension) -> str | None:
    """The soft's executable from exe_hints (globs, ~ and env vars expanded), newest first."""
    for hint in ext.manifest.exe_hints if ext.manifest else []:
        pattern = os.path.expandvars(os.path.expanduser(hint))
        for match in sorted(glob.glob(pattern), reverse=True):
            if os.path.isfile(match):
                return match
    return None


def bridges_dir() -> Path | None:
    """config/extensions/bridges, None while the pipe has no config folder."""
    from flux_flows.infrastructure import locations  # noqa: PLC0415  <read at the call, the pipe may change>

    try:
        return locations.extensions_dir() / "bridges"
    except RuntimeError:
        return None


def parse_manifest(text: str) -> BridgeManifest:
    """The manifest of a bridge.yml text. ValueError with every problem found."""
    try:
        data: object = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"YAML illisible : {exc}") from None
    if not isinstance(data, dict):
        raise ValueError("bridge.yml doit etre un dictionnaire")

    try:
        return BridgeManifest.model_validate(cast(object, data))
    except ValidationError as exc:
        problems: list[str] = []
        for error in exc.errors():
            where = ".".join(map(str, error["loc"]))
            problems.append(f"{where} : {error['msg']}")
        raise ValueError("; ".join(problems)) from None


def _signature(root: Path) -> tuple[tuple[str, int, int], ...]:
    signature: list[tuple[str, int, int]] = []
    try:
        for path in sorted(root.glob(f"*/{MANIFEST}")):
            stat = path.stat()
            signature.append((str(path), stat.st_mtime_ns, stat.st_size))
    except OSError:
        pass
    return tuple(signature)


def _read_folders(root: Path) -> list[Extension]:
    found: list[Extension] = []
    for folder in sorted(root.iterdir()):
        if not folder.is_dir() or folder.name.startswith((".", "_")):
            continue
        manifest_path = folder / MANIFEST
        if not manifest_path.is_file():
            continue
        try:
            manifest = parse_manifest(manifest_path.read_text(encoding="utf-8"))
            found.append(Extension(folder.name, folder, manifest, []))
        except (OSError, ValueError) as exc:
            found.append(Extension(folder.name, folder, None, [str(exc)]))
    return found


def _validate_all(found: list[Extension]) -> None:
    """Cross checks: shipped softs and prefixes, reserved prefixes, port overlaps, duplicates."""
    from flux_flows.bridges import softs  # noqa: PLC0415  <import cycle: softs looks extensions up>

    shipped_prefixes: dict[str, str] = {}
    for soft in softs.SOFTS.values():
        shipped_prefixes[soft.prefix] = soft.label

    taken = _taken_ranges()
    seen_prefix: dict[str, str] = {}
    seen_ranges: list[tuple[str, int, int]] = []
    for ext in found:
        manifest = ext.manifest
        if manifest is None:
            continue
        if manifest.soft != ext.soft:
            ext.errors.append(f"soft `{manifest.soft}` different du nom du dossier `{ext.soft}`")
        if manifest.soft in softs.SOFTS:
            ext.errors.append(f"soft `{manifest.soft}` deja livre avec FLUX")

        prefix = manifest.prefix
        if prefix in shipped_prefixes:
            ext.errors.append(f"prefixe `{prefix}` deja pris par {shipped_prefixes[prefix]}")
        elif prefix in softs.RESERVED_PREFIXES:
            ext.errors.append(f"prefixe `{prefix}` reserve (Photoshop, Unreal)")
        elif prefix in seen_prefix:
            ext.errors.append(f"prefixe `{prefix}` deja pris par l'extension {seen_prefix[prefix]}")
        else:
            seen_prefix[prefix] = manifest.soft

        low, high = manifest.ports.start, manifest.ports.stop
        for name, start, stop in taken + seen_ranges:
            if low < stop and start < high:
                ext.errors.append(f"ports {low}..{high - 1} chevauchent ceux de {name} ({start}..{stop - 1})")
                break
        else:
            seen_ranges.append((f"l'extension {manifest.soft}", low, high))


def _taken_ranges() -> list[tuple[str, int, int]]:
    ranges: list[tuple[str, int, int]] = []
    for name, (base, count) in plugged_ports().settings.dcc_port_ranges().items():
        ranges.append((name, base, base + count))
    return ranges
