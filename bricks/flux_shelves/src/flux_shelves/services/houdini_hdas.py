"""HoudiniHdas: build the FLUX HDAs live in a connected Houdini, install them where Houdini reads, remove them.

A live build regenerates every HDA from source, so a builder fix reaches the artists; each HDA is built on its own and
every failure is named. With Houdini closed, the last live build kept in the staging folder is copied instead, and the
missing ones are built the next time Houdini connects (`ensure_in_session`, called from the Houdini ping).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from flux_runtime.logs import get_logger

from flux_shelves.core.hda_builds import (
    ACTIVE_PREFS_CODE,
    HDA_BUILDS,
    HdaBuild,
    build_message,
    hda_filenames,
    missing_types_code,
    prefer_code,
    preferred_notes,
)
from flux_shelves.core.ports import BuildHda, Houdini
from flux_shelves.infrastructure.hda_files import copy_files, purge_hda_backups
from flux_shelves.infrastructure.user_dirs import UserDirs

log = get_logger(__name__)


@dataclass(frozen=True)
class HoudiniHdas:
    """The FLUX HDAs of the Houdini versions of one machine."""

    houdini: Houdini
    build_hda: BuildHda
    dirs: UserDirs
    # Copy of the last live build, used by an install while Houdini is closed.
    staging: Path

    def otls_dirs(self, version: str) -> list[Path]:
        """Every otls folder Houdini *version* may read."""
        return self.dirs.houdini_otls_dirs(version)

    def is_installed(self, version: str) -> bool:
        """True when every FLUX HDA is in one otls folder of *version* (the full list, not what was staged)."""
        return any(_holds_every_hda(otls) for otls in self.otls_dirs(version))

    def active_otls(self, version: str) -> Path | None:
        """The otls folder the connected Houdini reads, when it runs *version*; None otherwise."""
        try:
            reply = self.houdini.run(ACTIVE_PREFS_CODE, timeout=10.0)
        except Exception as exc:  # noqa: BLE001  any failure of the live session means "not known"
            log.debug("Active Houdini prefs lookup failed: %s", exc)
            return None

        answer = _as_list(reply.get("result")) if reply.get("ok") else []
        if len(answer) != 2:
            return None
        home, running = str(answer[0]), str(answer[1])
        if running != str(version):
            return None
        return Path(home) / "otls"

    def install(self, version: str) -> tuple[bool, str]:
        """Install the FLUX HDAs of Houdini *version*: built live when Houdini answers, else the staged copies."""
        otls_dirs = self.otls_dirs(version)
        if not otls_dirs:
            return False, f"Cannot resolve otls directory for Houdini {version}."
        purge_hda_backups(otls_dirs)

        if self._connected():
            # The open Houdini says which prefs it reads: the HDAs go there only, other copies become duplicates the
            # Shelf Manager offers to delete. Closed or another version: every candidate folder.
            active = self.active_otls(version)
            ok, message = self.build_live([active] if active is not None else otls_dirs)
            if ok:
                return ok, message
            # The staged copy of a failed HDA is an OLD build: "installed" would hide that nothing changed.
            log.warning("Live HDA build failed: %s", message)
            return False, message + " | les HDA en echec gardent leur ancienne version"

        return self._install_staged(otls_dirs)

    def build_live(self, otls_dirs: Sequence[Path]) -> tuple[bool, str]:
        """Build every FLUX HDA in the connected Houdini into otls_dirs[0], mirror it and refresh the staging copy."""
        target = otls_dirs[0]
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"Cannot create {target}: {exc}"

        built: list[HdaBuild] = []
        failed: list[str] = []
        for build in HDA_BUILDS:
            error = self._build_one(build, target / build.filename)
            if error is None:
                built.append(build)
            else:
                label = build.filename.removesuffix(".hda")
                failed.append(f"{label} : {error}")
                log.error("Live HDA build failed (%s): %s", label, error)

        built_files = sorted({build.filename for build in built})
        self._spread(target, built_files, [*otls_dirs[1:], self.staging])
        purge_hda_backups([*otls_dirs, self.staging])

        notes = preferred_notes(self._prefer([(b.category, b.type_name, str(target / b.filename)) for b in built]))
        return not failed, build_message(len(built_files), str(target), failed, notes)

    def ensure_in_session(self) -> dict[str, object]:
        """Build the FLUX HDAs in the connected Houdini when some node types are missing there.

        Builds into the prefs folder Houdini reports reading; nothing when every FLUX type is loaded.
        Returns {"built": bool, "missing": [...], "message": str}.
        """
        reply = self.houdini.run(missing_types_code(), timeout=30.0)
        result = reply.get("result") if reply.get("ok") else None
        if not isinstance(result, dict):
            return {"built": False, "missing": [], "message": f"check failed: {reply.get('error')}"}
        info = cast("dict[str, object]", result)

        missing = sorted({str(name) for name in _as_list(info.get("missing"))})
        if not missing:
            return {"built": False, "missing": [], "message": "all FLUX HDAs loaded"}

        log.info("Houdini %s lacks FLUX HDAs %s: live build", info.get("version"), missing)
        ok, message = self.build_live([Path(str(info.get("home"))) / "otls"])
        return {"built": ok, "missing": missing, "message": message}

    def remove(self, version: str) -> tuple[bool, str]:
        """Remove the staged FLUX HDAs from every otls folder of Houdini *version*."""
        otls_dirs = self.otls_dirs(version)
        if not otls_dirs:
            return False, f"Cannot resolve otls directory for Houdini {version}."

        staged = list(self.staging.glob("*.hda"))
        if not staged:
            return True, "No HDAs to remove."

        removed: list[str] = []
        errors: list[str] = []
        for otls in otls_dirs:
            for hda in staged:
                target = otls / hda.name
                if not target.is_file():
                    continue
                try:
                    target.unlink()
                    removed.append(str(target))
                    log.info("HDA removed: %s", target)
                except OSError as exc:
                    errors.append(f"{target}: {exc}")

        if errors:
            return False, f"Partial removal, errors: {'; '.join(errors)}"
        if not removed:
            return True, "HDAs were not installed."
        return True, f"Removed: {', '.join(removed)}"

    def _connected(self) -> bool:
        try:
            return self.houdini.is_connected()
        except Exception:  # noqa: BLE001  a broken link is a closed Houdini
            return False

    def _build_one(self, build: HdaBuild, output: Path) -> str | None:
        module, function = build.target.split(":")
        try:
            reply = self.build_hda(module, function, str(output))
        except Exception as exc:  # noqa: BLE001  one HDA failing never stops the others
            return str(exc)
        if reply.get("ok"):
            return None
        return str(reply.get("error") or "erreur inconnue")

    def _spread(self, source: Path, names: Sequence[str], destinations: Sequence[Path]) -> None:
        # Mirror into the other otls roots so Houdini finds it wherever it reads, and refresh the staging copy.
        for destination in destinations:
            try:
                copy_files(source, names, destination)
            except OSError as exc:
                log.warning("Could not copy live-built HDAs to %s: %s", destination, exc)

    def _prefer(self, expected: Sequence[tuple[str, str, str]]) -> list[dict[str, object]]:
        try:
            reply = self.houdini.run(prefer_code(expected), timeout=60.0)
        except Exception as exc:  # noqa: BLE001  the check is a report, never a failure
            log.warning("HDA preferred-definition check errored: %s", exc)
            return []
        if not reply.get("ok"):
            log.warning("HDA preferred-definition check failed: %s", reply.get("error"))
            return []

        rows = _as_list(reply.get("result"))
        return [cast("dict[str, object]", row) for row in rows if isinstance(row, dict)]

    def _install_staged(self, otls_dirs: Sequence[Path]) -> tuple[bool, str]:
        names = hda_filenames()
        staged = sorted(hda.name for hda in self.staging.glob("*.hda") if hda.name in names)
        missing = names - set(staged)
        later = f" | {len(missing)} HDA construits a la prochaine ouverture de Houdini" if missing else ""
        if not staged:
            return True, "Houdini ferme : les HDA FLUX seront construits a la prochaine ouverture de Houdini"

        try:
            for otls in otls_dirs:
                copy_files(self.staging, staged, otls)
                log.info("HDAs installed: %s → %s", staged, otls)
        except OSError as exc:
            return False, f"HDA copy failed: {exc}"
        return True, f"HDAs installed → {', '.join(str(otls) for otls in otls_dirs)}{later}"


def _holds_every_hda(otls: Path) -> bool:
    return all((otls / name).is_file() for name in hda_filenames())


def _as_list(value: object) -> list[object]:
    # A Houdini reply is plain JSON: a list stays a list, anything else is no list.
    return cast("list[object]", value) if isinstance(value, list) else []
