"""Publish one file as the next version of a department, without FLUX.

    python publish.py FILE FOLDER --department model --prim hero --fps 25
    python publish.py FILE FOLDER

FOLDER is the one that holds `v001/`, `v002/` and `live/`. A USD of a department is cleaned and checked first, like
FLUX does; any other file is copied as it is. The version is written once, then `live/` follows it, unless somebody
locked it. Runs in any Python 3.11 or newer that has `pxr`: `pip install usd-core`, hython or mayapy.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

import argparse
import getpass
import json
import re
import shutil
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from flux_usd import DEPARTMENTS, Finding, Level, UsdFileError, check_file, clean_file
from flux_usd.services.format.checking import Expected
from pxr import Sdf

_USD = frozenset({".usd", ".usda", ".usdc"})
_VERSION = re.compile(r"v(\d{3,})$")
_LIVE_NAME = re.compile(r"(?P<base>.+)_live(_[A-Za-z0-9]+)?\.")
_TEMPORARY = "~flux_tmp_"
# What a layer placed over the version must say again: USD only reads them in the file that is opened.
_ROOT_FIELDS = (
    "defaultPrim",
    "upAxis",
    "metersPerUnit",
    "timeCodesPerSecond",
    "framesPerSecond",
    "startTimeCode",
    "endTimeCode",
)


class PublishRefusedError(Exception):
    """Nothing was published, for the reason given."""


@dataclass(frozen=True)
class Request:
    file: Path
    folder: Path
    name: str
    """The publish name, without version nor extension."""
    element: str
    """In a shot, the copy that the file is about: `hero01`. Empty for the others."""
    department: str
    prim: str
    fps: float
    meters_per_unit: float
    accept_warnings: bool


def main(argv: list[str] | None = None) -> int:
    """Run the command; 1 when the publish is refused."""
    try:
        version_file, lock = publish(_read_request(argv))
    except (PublishRefusedError, UsdFileError, ValueError, OSError) as exc:
        sys.stderr.write(f"Not published: {exc}\n")
        return 1
    sys.stdout.write(f"{version_file}\n")
    if lock:
        sys.stdout.write(f"live stays where it is, locked on {lock}\n")
    return 0


def publish(request: Request) -> tuple[Path, str]:
    """The version file, and the version that live is locked on, empty when live followed."""
    request.folder.mkdir(parents=True, exist_ok=True)
    # Beside the version folders, at their depth: the relative paths written in it stay right once it is moved.
    staging = request.folder / f"{_TEMPORARY}{uuid.uuid4().hex}"
    staging.mkdir()
    try:
        prepared = staging / f"new{request.file.suffix}"
        if request.department:
            _write_department_file(request, prepared)
        else:
            shutil.copy2(request.file, prepared)

        version = _make_version_folder(request.folder)
        version_file = version / _file_name(request, version.name)
        prepared.replace(version_file)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    lock = _locked_version(request.folder / "live")
    if not lock:
        _write_live(request, version_file)
    return version_file, lock


def _write_department_file(request: Request, prepared: Path) -> None:
    department = DEPARTMENTS[request.department]
    clean_file(request.file, prepared, department, request.prim, request.fps)

    expected = Expected(request.prim, request.fps, meters_per_unit=request.meters_per_unit)
    findings = check_file(prepared, department, expected)
    refusing: list[Finding] = []
    for finding in findings:
        if finding.level is Level.BLOCKING or not request.accept_warnings:
            refusing.append(finding)
    if refusing:
        problems = "\n".join(f"  {finding.level}: {finding.message}" for finding in refusing)
        raise PublishRefusedError(f"the check found problems\n{problems}")


def _make_version_folder(folder: Path) -> Path:
    numbers = [0]
    for child in folder.iterdir():
        match = _VERSION.match(child.name)
        if match:
            numbers.append(int(match.group(1)))
    # Refused when a colleague took the number meanwhile: running the command again takes the next one.
    version = folder / f"v{max(numbers) + 1:03d}"
    version.mkdir()
    return version


def _file_name(request: Request, label: str) -> str:
    """`label` is a version, `v003`, or `live`."""
    element = f"_{request.element}" if request.element else ""
    return f"{request.name}_{label}{element}{request.file.suffix}"


# ── live ──────────────────────────────────────────────────────────────────────


def _locked_version(live: Path) -> str:
    if not live.is_dir():
        return ""
    for file in live.iterdir():
        locked = _notes_of(file).get("lock_version")
        if locked:
            return str(locked)
    return ""


def _notes_of(file: Path) -> dict[str, object]:
    """What FLUX wrote about a live file: in the layer for a USD, in a JSON beside the others."""
    if file.suffix in _USD:
        layer = Sdf.Layer.FindOrOpen(str(file))
        return dict(layer.customLayerData.get("flux", {})) if layer else {}
    if file.name.endswith((".flux.json", ".link")):
        return dict(json.loads(file.read_text(encoding="utf-8")))
    return {}


def _write_live(request: Request, version_file: Path) -> None:
    live = request.folder / "live" / _file_name(request, "live")
    live.parent.mkdir(exist_ok=True)
    notes = {
        "version": version_file.parent.name,
        "target": f"../{version_file.parent.name}/{version_file.name}",
        "published_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "user": getpass.getuser(),
    }

    # Written beside, then moved: a software that reads live never sees half a file.
    prepared = live.with_name(f"{_TEMPORARY}{uuid.uuid4().hex}{live.suffix}")
    if live.suffix in _USD:
        _write_live_layer(prepared, version_file, notes)
        prepared.replace(live)
        return
    shutil.copy2(version_file, prepared)
    prepared.replace(live)
    live.with_name(f"{live.name}.flux.json").write_text(json.dumps(notes, indent=2), encoding="utf-8")


def _write_live_layer(prepared: Path, version_file: Path, notes: dict[str, str]) -> None:
    # Held here: USD forgets a layer that nobody holds, and its root with it.
    version = Sdf.Layer.FindOrOpen(str(version_file))
    published = version.pseudoRoot
    layer = Sdf.Layer.CreateAnonymous(".usda")
    for field in _ROOT_FIELDS:
        if published.HasInfo(field):
            layer.pseudoRoot.SetInfo(field, published.GetInfo(field))
    layer.subLayerPaths = [notes["target"]]
    layer.customLayerData = {"flux": notes}
    # Text in a `.usd` too: anyone can read which version is live, and repair it by hand. A `.usdc` cannot be text.
    text = {} if prepared.suffix == ".usdc" else {"format": "usda"}
    if not layer.Export(str(prepared), args=text):
        raise OSError(f"cannot write {prepared}")


# ── the request ───────────────────────────────────────────────────────────────


def _read_request(argv: list[str] | None) -> Request:
    parser = argparse.ArgumentParser(description="Publish one file as the next version, without FLUX.")
    parser.add_argument("file", type=Path)
    parser.add_argument("folder", type=Path, help="the one that holds v001/ and live/")
    parser.add_argument("--name", default="", help="publish name, read from live/ when there is one")
    parser.add_argument("--department", default="", choices=sorted(DEPARTMENTS), help="cleans and checks the USD")
    parser.add_argument("--prim", default="", help="hero, or in a shot /assets/char/hero01")
    parser.add_argument("--element", default="", help="in a shot, the copy that the file is about: hero01")
    parser.add_argument("--fps", type=float, default=0.0, help="frame rate of the project")
    parser.add_argument("--meters-per-unit", type=float, default=1.0, help="0.01 for a project in centimetres")
    parser.add_argument("--accept-warnings", action="store_true")
    given = parser.parse_args(argv)

    if given.department and not (given.prim and given.fps):
        parser.error("--department needs --prim and --fps")
    if not given.department and given.file.suffix in _USD:
        parser.error("a USD file needs --department, --prim and --fps")
    given.name = given.name or _published_name(given.folder)
    if not given.name:
        parser.error("nothing is published in this folder yet: give --name")
    return Request(**vars(given))


def _published_name(folder: Path) -> str:
    names: set[str] = set()
    for file in (folder / "live").glob("*"):
        match = _LIVE_NAME.match(file.name)
        if match:
            names.add(match["base"])
    return names.pop() if len(names) == 1 else ""


if __name__ == "__main__":
    sys.exit(main())
