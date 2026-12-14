"""KeyframePlayer: open pipeline videos in Keyframe Pro.

Two ways in. With the external API (licensed Keyframe Pro), a project: one timeline with the asked videos in
order, the other videos of the same folders imported beside it. Otherwise the command line, any edition: it opens
one file (several files on one line were never verified), so the fallback opens the first video and says so.
Nothing is copied: Keyframe reads the files where the pipeline wrote them.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_review.core.errors import KeyframeError
from flux_review.core.media import MediaItem
from flux_review.core.ports import ConfiguredExe, StartPlayer
from flux_review.infrastructure.install_scan import find_installed
from flux_review.infrastructure.keyframe_api import API_PORT, KeyframeClient, port_open, reply_child
from flux_review.infrastructure.media_files import sibling_videos, split_items

# Folder of the Keyframe project holding the sibling videos.
SIBLINGS_FOLDER = "Même dossier (FLUX)"

log = get_logger(__name__)


class KeyframePlayer:
    """Opens videos in Keyframe; *environment* gives the install roots, *api_port* the external API."""

    def __init__(
        self,
        configured_exe: ConfiguredExe,
        start: StartPlayer,
        environment: Mapping[str, str],
        api_port: int = API_PORT,
        launch_wait: float = 20.0,
    ) -> None:
        self._configured_exe = configured_exe
        self._start = start
        self._environment = environment
        self._api_port = api_port
        self._launch_wait = launch_wait

    def find_executable(self) -> Path | None:
        """The Keyframe exe: the one chosen in the pipe's settings, else the newest install found."""
        configured = self._configured_exe()
        if configured and Path(configured).is_file():
            return Path(configured)

        return find_installed(self._environment)

    def status(self) -> dict[str, object]:
        """What this machine offers: {installed, exe, flavor 'pro' | 'mp', api state}."""
        exe = self.find_executable()
        return {
            "installed": exe is not None,
            "exe": str(exe) if exe else "",
            "flavor": _flavor(exe) if exe else "",
            "api": self._api_state(),
        }

    def open_media(self, items: list[MediaItem], title: str = "FLUX", with_siblings: bool = True) -> dict[str, object]:
        """Open *items* (in order) in Keyframe.

        Returns {mode 'api' | 'cli', opened, skipped, siblings, message} (+ api state in cli mode). Raises
        KeyframeError not_installed, nothing_to_open or launch_failed.
        """
        playable, skipped = split_items(items)
        for item in skipped:
            log.info("Keyframe skip %s: %s", item.get("path"), item["reason"])
        if not playable:
            reason = f" ({skipped[0]['reason']})" if skipped else ""
            raise KeyframeError("nothing_to_open", "Aucune vidéo lisible à ouvrir" + reason)

        exe = self.find_executable()
        siblings = sibling_videos(playable) if with_siblings else []
        first_file = playable[0]["path"]

        # Keyframe not running: start it on the first file. If its API turns out to be unavailable (demo mode),
        # that start already is the fallback.
        started_on_first_file = False
        if not port_open(self._api_port):
            self._start_on(exe, first_file)
            started_on_first_file = True
            self._wait_for_api()

        api_state, sibling_count = self._open_through_api(title, playable, siblings)
        if sibling_count is not None:
            return {"mode": "api", "opened": playable, "skipped": skipped, "siblings": sibling_count, "message": ""}

        if not started_on_first_file:
            self._start_on(exe, first_file)

        message = (
            "API externe désactivée (Keyframe Pro sans licence, mode démo)"
            if api_state == "not_licensed"
            else "API externe de Keyframe injoignable"
        )
        if len(playable) > 1 or siblings:
            message += " : seule la première vidéo est ouverte"

        log.info("Keyframe CLI fallback (%s): %s", api_state, first_file)
        return {
            "mode": "cli",
            "opened": playable[:1],
            "skipped": skipped,
            "siblings": 0,
            "api": api_state,
            "message": message,
        }

    def _api_state(self) -> str:
        if not port_open(self._api_port):
            return "not_running"

        client = KeyframeClient(self._api_port, timeout=3.0)
        if not client.connect():
            return "error"
        try:
            return client.initialize()
        finally:
            client.close()

    def _start_on(self, exe: Path | None, file: str) -> None:
        if exe is None:
            raise KeyframeError("not_installed", "Keyframe Pro n'est pas installé sur ce poste")
        try:
            self._start(exe, file)
        except OSError as exc:
            raise KeyframeError("launch_failed", f"Lancement de Keyframe impossible : {exc}") from exc

    def _wait_for_api(self) -> None:
        deadline = time.monotonic() + self._launch_wait
        while time.monotonic() < deadline and not port_open(self._api_port):
            time.sleep(0.3)

    def _open_through_api(self, title: str, playable: list[MediaItem], siblings: list[Path]) -> tuple[str, int | None]:
        """(API state, siblings imported); the count is None when the project was not built."""
        client = KeyframeClient(self._api_port)
        if not port_open(self._api_port) or not client.connect():
            return "not_running", None

        try:
            state = client.initialize()
            if state != "ready":
                return state, None
            sibling_count = _build_project(client, title, playable, siblings)
        except (OSError, ValueError) as exc:
            log.warning("Keyframe API session failed: %s", exc)
            return "error", None
        finally:
            client.close()

        log.info(
            "Keyframe API: opened %d item(s) + %d sibling(s) in '%s': %s",
            len(playable),
            sibling_count,
            title,
            [item["path"] for item in playable],
        )
        return state, sibling_count


def _flavor(exe: Path) -> str:
    return "pro" if "pro" in exe.name.lower() else "mp"


def _build_project(client: KeyframeClient, title: str, playable: list[MediaItem], siblings: list[Path]) -> int:
    """A new project: *playable* in a timeline named *title*, *siblings* in a folder; returns siblings imported."""
    client.call("new_project", empty=True)
    timeline_id = reply_child(client.call("add_timeline", name=title, parent_id=""), "timeline")["id"]

    for item in playable:
        imported = client.call(
            "import_file",
            file_path=item["path"],
            name=item.get("label") or "",
            range_start=-1,
            range_end=-1,
            parent_id="",
        )
        source_id = reply_child(imported, "source")["id"]
        client.call("insert_element_in_timeline", source_id=source_id, timeline_id=timeline_id, index=-1)

    # A sibling refused by Keyframe is logged and skipped: the asked edit is already there.
    sibling_count = 0
    if siblings:
        folder_id = reply_child(client.call("add_folder", name=SIBLINGS_FOLDER, parent_id=""), "folder")["id"]
        for path in siblings:
            try:
                client.call(
                    "import_file", file_path=str(path), name="", range_start=-1, range_end=-1, parent_id=folder_id
                )
            except KeyframeError as exc:
                log.warning("Keyframe sibling import failed %s: %s", path, exc)
                continue
            sibling_count += 1

    client.call("set_active_in_viewer", id=timeline_id, index=0)
    client.call("set_viewer_layout", layout="single")
    return sibling_count
