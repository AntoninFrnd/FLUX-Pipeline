"""Install the FLUX bridge of every detected DCC in one go ("Installer tous les bridges").

The installers are given: one per DCC with install(exe) -> {success, message} (the in-app autostart of
each DCC), and Photoshop's library installer, which needs no exe. One DCC failing never stops the others.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from typing import Any, Protocol

from flux_runtime.logs import get_logger

log = get_logger(__name__)

NOT_DETECTED = "Logiciel non détecté"

# One line of the report: {dcc, status: ok | skip | error, message}.
BridgeReport = dict[str, str]


class BridgeInstaller(Protocol):
    """The bridge installer of one DCC."""

    def install(self, exe: str) -> Mapping[str, Any]:
        """Install the bridge for the DCC at *exe*; returns {success, message}."""
        ...


def install_all_bridges(
    installed: Mapping[str, str],
    installers: Mapping[str, BridgeInstaller],
    photoshop_installer: Callable[[], Mapping[str, Any]] | None = None,
) -> list[BridgeReport]:
    """Install the bridge of every DCC of *installers* found in *installed* ({launcher key: exe})."""
    reports: list[BridgeReport] = []

    for launcher_key, installer in installers.items():
        exe = installed.get(launcher_key)
        if not exe:
            reports.append(_report(launcher_key, "skip", NOT_DETECTED))
            continue
        reports.append(_run(launcher_key, partial(installer.install, exe), "success"))

    if photoshop_installer is not None:
        if installed.get("photoshop"):
            reports.append(_run("photoshop", photoshop_installer, "ok"))
        else:
            reports.append(_report("photoshop", "skip", NOT_DETECTED))

    return reports


def _run(launcher_key: str, install: Callable[[], Mapping[str, Any]], success_key: str) -> BridgeReport:
    """Run one installer and turn its answer, or its failure, into a report line."""
    try:
        answer = install()
    except Exception as exc:  # noqa: BLE001  one DCC failing never stops the others
        log.warning("Bridge install failed for %s: %s", launcher_key, exc)
        return _report(launcher_key, "error", str(exc))

    succeeded = bool(answer.get(success_key))
    message = str(answer.get("message") or ("Installé" if succeeded else "Echec"))
    return _report(launcher_key, "ok" if succeeded else "error", message)


def _report(launcher_key: str, status: str, message: str) -> BridgeReport:
    return {"dcc": launcher_key, "status": status, "message": message}
