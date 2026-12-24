"""The kit that a project carries to be continued without FLUX: `<project>/_pipeline/`.

- PRODUIRE_SANS_FLUX.md: the written procedure
- kit_version.json: the FLUX that wrote it
- scripts/publish.py: publish a version by hand
- scripts/flux_usd/: read, clean, check and assemble USD files
- usd/houdini22.0/: the resolver of the scenes frozen on their versions, as a Houdini package
"""

from __future__ import annotations

import json
import shutil
from importlib.util import find_spec
from pathlib import Path

from core.constants import APP_VERSION, KIT_DIR
from flux_runtime.logs import get_logger

log = get_logger(__name__)

_RESOURCES = Path(__file__).resolve().parents[2] / "resources"
_NOT_COPIED = shutil.ignore_patterns("__pycache__", "*.pyc")
_PACKAGE = "flux_usd_resolver.json"


def write_project_kit(project: Path) -> Path:
    """Write the kit, over the one of an older FLUX. Files that somebody added to it stay. Raises OSError."""
    kit = project / KIT_DIR
    shutil.copytree(_RESOURCES / "project_kit", kit, ignore=_NOT_COPIED, dirs_exist_ok=True)
    shutil.copytree(_usd_brick(), kit / "scripts" / "flux_usd", ignore=_NOT_COPIED, dirs_exist_ok=True)

    resolvers = kit / "usd"
    shutil.copytree(_RESOURCES / "usd_resolver", resolvers, ignore=_NOT_COPIED, dirs_exist_ok=True)
    for resolver in resolvers.iterdir():
        _write_json(resolver / _PACKAGE, _houdini_package())

    # The last one: a kit cut short keeps the version of the previous one.
    _write_json(kit / "kit_version.json", {"flux": APP_VERSION})
    log.info("Project kit written in %s", kit)
    return kit


def _usd_brick() -> Path:
    # Found without importing it: its import loads pxr, which writing files does not need.
    spec = find_spec("flux_usd")
    if spec is None or not spec.submodule_search_locations:
        raise FileNotFoundError("flux_usd is not installed with FLUX")
    return Path(next(iter(spec.submodule_search_locations)))


def _houdini_package() -> dict[str, object]:
    # Houdini gives the folder of the package file itself: the kit works wherever the project is copied.
    return {"env": [{"PXR_PLUGINPATH_NAME": {"value": "$HOUDINI_PACKAGE_PATH", "method": "prepend"}}]}


def _write_json(file: Path, document: dict[str, object]) -> None:
    file.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
