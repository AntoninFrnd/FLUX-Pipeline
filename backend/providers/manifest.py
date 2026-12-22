# pipe.yaml: the per-project manifest that picks the provider of each contract and the active
# bricks (milestones 2 and 7). Decisions 2026-11-29:
#   * one file per project, at <DOSSIER_PROJETS>/<project>/pipe.yaml; no file = all native;
#   * the Kitsu token is never in the file: `token_env` names the environment variable
#     the sidecar reads it from;
#   * an invalid file is an error for that project (ManifestError -> 503 on its contract
#     routes), never a silent fallback to native.
#
#   version: 1
#   providers:            # every key optional, default native
#     entities: kitsu     # native | kitsu
#     profile: kitsu      # native | kitsu
#     locations: native   # native only (Kitsu does not own FLUX publish paths)
#   bricks: [accounts, folders, production, roles, settings, system, flows, review]
#                         # optional: the active bricks, no key = every brick. The six first are required.
#   kitsu:                # required when a provider is kitsu
#     url: http://localhost/api
#     token_env: FLUX_KITSU_TOKEN
#     type_map: {Characters: char}      # optional, see providers/kitsu/vocab.py
#     step_map: {Modeling: geo}
#     status_map: {wip: WIP}
#
# The Kitsu project name must equal the FLUX project folder name (the routes check the
# project by exact name through the Entities provider).
# An inactive brick stays loaded (one backend serves several projects): its Flows nodes are not
# offered nor run in this project. The names are those of brick_table.py.
# Parsing only: building the providers is providers/registry.py's job.

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import yaml
from brick_table import BRICK_NAMES, REQUIRED_BRICKS

MANIFEST_NAME = "pipe.yaml"
CONTRACTS = ("entities", "profile", "locations")
ALLOWED = {
    "entities": ("native", "kitsu"),
    "profile": ("native", "kitsu"),
    "locations": ("native",),
}
_TOP_KEYS = {"version", "providers", "bricks", "kitsu"}
_KITSU_KEYS = {"url", "token_env", "type_map", "step_map", "status_map"}
_MAP_KEYS = ("type_map", "step_map", "status_map")


class ManifestError(ValueError):
    """pipe.yaml exists but cannot be used; the message is shown to the user."""


@dataclass(frozen=True)
class KitsuSettings:
    url: str
    token_env: str
    type_map: Mapping[str, str] = field(default_factory=dict[str, str])
    step_map: Mapping[str, str] = field(default_factory=dict[str, str])
    status_map: Mapping[str, str] = field(default_factory=dict[str, str])

    def token(self) -> str:
        """The token from the environment; ManifestError when unset or empty."""
        value = os.environ.get(self.token_env, "").strip()
        if not value:
            raise ManifestError(f"pipe.yaml : variable d'environnement {self.token_env} absente (jeton Kitsu)")
        return value


@dataclass(frozen=True)
class Manifest:
    providers: Mapping[str, str]
    kitsu: KitsuSettings | None = None
    bricks: tuple[str, ...] = BRICK_NAMES  # the active ones, in table order

    def provider(self, contract: str) -> str:
        return self.providers.get(contract, "native")


NATIVE = Manifest(providers={})


def _str_map(value: object, where: str) -> dict[str, str]:
    if value is None:
        return {}
    error = ManifestError(f"pipe.yaml : {where} doit etre une table texte -> texte")
    if not isinstance(value, dict):
        raise error
    table = cast("dict[object, object]", value)
    for key, item in table.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise error
    return dict(cast("dict[str, str]", table))


def _unknown(keys: set[object], allowed: set[str], where: str) -> None:
    extra = sorted(str(k) for k in keys - allowed)
    if extra:
        raise ManifestError(f"pipe.yaml : cle inconnue dans {where} : {', '.join(extra)}")


def _active_bricks(value: object) -> tuple[str, ...]:
    """The active bricks in table order; an unknown name or a missing required one is refused."""
    if not isinstance(value, list):
        raise ManifestError("pipe.yaml : bricks doit etre une liste de noms")
    names = cast("list[object]", value)
    unknown = [str(name) for name in names if name not in BRICK_NAMES]
    if unknown:
        raise ManifestError(
            f"pipe.yaml : brique inconnue dans bricks : {', '.join(unknown)} (possibles : {', '.join(BRICK_NAMES)})"
        )
    missing = [name for name in REQUIRED_BRICKS if name not in names]
    if missing:
        raise ManifestError(f"pipe.yaml : bricks doit garder {', '.join(missing)} (indispensable au pipe)")
    return tuple(name for name in BRICK_NAMES if name in names)


def parse_manifest(data: object) -> Manifest:
    """Validate the decoded YAML of a pipe.yaml. An empty file is the native manifest."""
    if data is None:
        return NATIVE
    if not isinstance(data, dict):
        raise ManifestError("pipe.yaml : le fichier doit etre une table")
    data = cast("dict[str, Any]", data)
    _unknown(set(data), _TOP_KEYS, "la racine")
    if data.get("version", 1) != 1:
        raise ManifestError(f"pipe.yaml : version non geree : {data.get('version')!r}")

    raw: object = data.get("providers") or {}
    if not isinstance(raw, dict):
        raise ManifestError("pipe.yaml : providers doit etre une table")
    raw = cast("dict[str, Any]", raw)
    _unknown(set(raw), set(CONTRACTS), "providers")
    providers: dict[str, str] = {}
    for contract, name in raw.items():
        if name not in ALLOWED[contract]:
            raise ManifestError(
                f"pipe.yaml : provider {name!r} non gere pour {contract} (possibles : {', '.join(ALLOWED[contract])})"
            )
        providers[contract] = name

    bricks = _active_bricks(data["bricks"]) if "bricks" in data else BRICK_NAMES

    kitsu = None
    raw_kitsu = data.get("kitsu")
    if "kitsu" in providers.values() or raw_kitsu is not None:
        if not isinstance(raw_kitsu, dict):
            raise ManifestError("pipe.yaml : section kitsu (url, token_env) requise")
        raw_kitsu = cast("dict[str, Any]", raw_kitsu)
        _unknown(set(raw_kitsu), _KITSU_KEYS, "kitsu")
        url, token_env = raw_kitsu.get("url"), raw_kitsu.get("token_env")
        if not isinstance(url, str) or not url.strip():
            raise ManifestError("pipe.yaml : kitsu.url manquant")
        if not isinstance(token_env, str) or not token_env.strip():
            raise ManifestError(
                "pipe.yaml : kitsu.token_env manquant (nom de la variable "
                "d'environnement du jeton, jamais le jeton lui-meme)"
            )
        maps: dict[str, dict[str, str]] = {}
        for key in _MAP_KEYS:
            maps[key] = _str_map(raw_kitsu.get(key), f"kitsu.{key}")
        kitsu = KitsuSettings(url=url.strip(), token_env=token_env.strip(), **maps)
    return Manifest(providers=providers, kitsu=kitsu, bricks=bricks)


def manifest_path(project: str) -> Path | None:
    """<DOSSIER_PROJETS>/<project>/pipe.yaml, or None for a name that is not a plain folder."""
    if not project or project in (".", "..") or Path(project).name != project:
        return None
    from core.paths import get_projects_dir  # noqa: PLC0415 - loaded on use

    return get_projects_dir() / project / MANIFEST_NAME


def load_manifest(path: Path) -> Manifest:
    """Read *path*; a missing file is the native manifest."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return NATIVE
    except OSError as exc:
        raise ManifestError(f"pipe.yaml illisible : {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ManifestError(f"pipe.yaml : YAML invalide : {exc}") from exc
    return parse_manifest(data)
