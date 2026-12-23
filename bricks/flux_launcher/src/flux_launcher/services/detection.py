"""Find the DCCs installed on this machine: a version asked for, else the exe the user chose, else the newest one.

Sources of an install, in order: FLUX_<NAME>_EXE (then the only candidate), the registry (joins the first
pattern group), the glob patterns of install_patterns. Only existing files are kept.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_launcher.core.install_patterns import (
    EXE_OVERRIDE_VARIABLES,
    INSTALL_NAMES,
    pattern_groups,
    version_key,
    version_name,
)
from flux_launcher.core.ports import CustomPaths
from flux_launcher.infrastructure.file_version import file_version
from flux_launcher.infrastructure.install_scan import glob_files, is_file, registry_candidates

log = get_logger(__name__)

# Paths already reported missing: the app polls detection, one warning per path is enough.
_reported_missing: set[str] = set()

# Exe paths the registry declares for a launcher key.
RegistryReader = Callable[[str], list[str]]


class VersionNotInstalledError(LookupError):
    """The version asked for is not on this machine; *installed* names the ones that are, best first."""

    def __init__(self, launcher_key: str, version: str, installed: list[str]) -> None:
        found = ", ".join(installed) or "none"
        super().__init__(f"{launcher_key} {version} is not installed on this machine (installed: {found})")
        self.version = version
        self.installed = installed


class Detector:
    """Detection of the DCCs of one machine, with the exe paths the user chose by hand."""

    def __init__(
        self,
        custom_paths: CustomPaths,
        environ: Mapping[str, str],
        read_registry: RegistryReader = registry_candidates,
    ) -> None:
        self._custom_paths = custom_paths
        self._environ = environ
        self._read_registry = read_registry

    def installed(self) -> dict[str, str]:
        """{launcher key: exe} of every DCC found, the chosen exe first, else the best candidate."""
        found: dict[str, str] = {}

        for launcher_key in INSTALL_NAMES:
            exe = self._chosen_exe(launcher_key) or next(iter(self.candidates(launcher_key)), None)
            if exe:
                found[launcher_key] = exe

        return found

    def resolve(self, launcher_key: str) -> str | None:
        """The exe of *launcher_key*: the one chosen by hand, else the best one detected, else None."""
        return self._chosen_exe(launcher_key) or next(iter(self.candidates(launcher_key)), None)

    def versions(self, launcher_key: str) -> dict[str, str]:
        """{version: exe} of the installs of *launcher_key*, the one chosen by hand first, then best first.

        The folders name the version, else the exe itself (Substance Painter). An install with neither is left
        out: it cannot be asked for.
        """
        exes = [self._chosen_exe(launcher_key) or "", *self.candidates(launcher_key)]
        found: dict[str, str] = {}

        for exe in exes:
            version = version_name(exe) or file_version(exe)
            if version:
                found.setdefault(version, exe)

        return found

    def resolve_version(self, launcher_key: str, version: str) -> str:
        """The exe of *launcher_key* in *version*; VersionNotInstalledError when this machine lacks it."""
        installed = self.versions(launcher_key)
        if version not in installed:
            raise VersionNotInstalledError(launcher_key, version, list(installed))
        return installed[version]

    def candidates(self, launcher_key: str) -> list[str]:
        """Every install of *launcher_key* on this machine, best first (priority group, then newest)."""
        install_name = INSTALL_NAMES.get(launcher_key)
        if install_name is None:
            return []

        forced = self._override_exe(install_name)
        if forced:
            return [forced]

        seen: set[str] = set()
        ordered: list[str] = []
        groups = pattern_groups(self._environ).get(install_name) or [[]]

        for index, group in enumerate(groups):
            declared = list(self._read_registry(launcher_key)) if index == 0 else []
            for pattern in group:
                declared.extend(glob_files(pattern))
            found = _new_existing_files(declared, seen)
            # Stable sort: equal versions keep the discovery order (registry first).
            ordered.extend(sorted(found, key=version_key, reverse=True))

        return ordered

    def find_and_remember(self, launcher_key: str) -> str | None:
        """The exe of *launcher_key*, remembered as its chosen one; None when nothing is found.

        An exe already chosen stays: detecting again must not replace Maya 2025 by the newest install.
        An exe forced by FLUX_<NAME>_EXE is not remembered: it stops applying with the variable.
        """
        install_name = INSTALL_NAMES.get(launcher_key)
        if install_name is None:
            log.warning("Unknown DCC key: %s", launcher_key)
            return None

        chosen = self._chosen_exe(launcher_key)
        if chosen:
            return chosen

        candidates = self.candidates(launcher_key)
        if not candidates:
            log.info("No install found for %s", launcher_key)
            return None

        best = candidates[0]
        if not self._override_exe(install_name):
            self._custom_paths.set(launcher_key, best)
        log.info("Found %s: %s (other installs: %s)", launcher_key, best, candidates[1:])
        return best

    def choose(self, launcher_key: str, exe: str) -> None:
        """Remember *exe* as the exe of *launcher_key*."""
        self._custom_paths.set(launcher_key, exe)
        log.info("Chosen exe for %s: %s", launcher_key, exe)

    def find_next_to(self, launcher_key: str, program: str, version: str | None = None) -> Path | None:
        """*program* (hython.exe, mayapy.exe) installed next to the exe of *launcher_key*.

        With a *version*, next to that one or nowhere: VersionNotInstalledError when this machine lacks it.
        Without, the exe chosen by hand is tried first, then every install found, best first.
        """
        if version:
            exes = [self.resolve_version(launcher_key, version)]
        else:
            exes = [self._chosen_exe(launcher_key) or "", *self.candidates(launcher_key)]

        for exe in exes:
            beside = Path(exe).parent / program
            if exe and beside.is_file():
                return beside
        return None

    def _chosen_exe(self, launcher_key: str) -> str | None:
        """The exe chosen by hand when it still exists; a vanished one (uninstalled) is reported once."""
        chosen = self._custom_paths.get(launcher_key)
        if not chosen:
            return None
        if Path(chosen).is_file():
            return chosen

        _report_missing_once(chosen, "Chosen exe of %s not found: %s (detection used)", launcher_key, chosen)
        return None

    def _override_exe(self, install_name: str) -> str | None:
        """The exe named by FLUX_<NAME>_EXE when it exists; a missing file is reported once and ignored."""
        variable = EXE_OVERRIDE_VARIABLES.get(install_name, "")
        value = (self._environ.get(variable) or "").strip().strip('"')
        if not value:
            return None
        if is_file(value):
            return os.path.normpath(value)

        _report_missing_once(f"{variable}={value}", "%s not found: %s (detection used)", variable, value)
        return None


def _new_existing_files(paths: list[str], seen: set[str]) -> list[str]:
    """The existing files of *paths* not in *seen* yet (normalised, case ignored); *seen* grows."""
    found: list[str] = []

    for path in paths:
        key = os.path.normcase(os.path.normpath(path))
        if key not in seen and is_file(path):
            seen.add(key)
            found.append(os.path.normpath(path))

    return found


def _report_missing_once(key: str, message: str, *arguments: object) -> None:
    if key in _reported_missing:
        return
    _reported_missing.add(key)
    log.warning(message, *arguments)
