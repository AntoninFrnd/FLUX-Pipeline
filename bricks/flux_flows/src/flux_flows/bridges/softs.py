"""The softs the Flows talk to (02_NODES §1, §8; 01 §12).

One entry per soft id of the flows (maya, houdini, nuke...): its key in the
host's port table (ports.py, dcc_port_ranges) and the launcher's install names, its key for the launcher
(features/launcher/api.launch_dcc), its node prefix and its transport.
P6a uses maya and houdini, P6b the six others; the extension bridges (P6c, bridge.yml in
CONFIG/extensions/bridges/) are looked up after them (extension.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import cast

from flux_flows.ports import plugged_ports


@dataclass(frozen=True)
class Soft:
    soft: str               # id used in params and session types (session[maya])
    label: str              # Maya, Houdini...
    prefix: str             # node prefix (may, hou...)
    dcc_key: str            # key in the host's port table (Maya, Houdini, SubstanceP...)
    launcher_key: str       # launch_dcc key (maya, houdini, substance_painter...)
    transport: str          # command_port | http | tcp_json | file_mailbox | com
    ping: dict[str, str] = field(default_factory=dict[str, str])   # tcp_json ping payload
    headless: str | None = None                           # hython | mayapy (P6a)
    extension: bool = False                               # a bridge.yml soft (P6c)
    mailbox: str | None = None                            # file_mailbox folder name (extension)


SOFTS: dict[str, Soft] = {
    "maya": Soft("maya", "Maya", "may", "Maya", "maya", "command_port", headless="mayapy"),
    "houdini": Soft("houdini", "Houdini", "hou", "Houdini", "houdini", "http", headless="hython"),
    "nuke": Soft("nuke", "Nuke", "nk", "Nuke", "nuke", "tcp_json", {"cmd": "ping"}),
    "painter": Soft("painter", "Substance Painter", "sp", "SubstanceP", "substance_painter", "tcp_json",
                    {"action": "ping"}),
    "designer": Soft("designer", "Substance Designer", "sd", "SubstanceD", "substance_designer", "tcp_json",
                     {"action": "ping"}),
    "marvelous": Soft("marvelous", "Marvelous Designer", "mvd", "Marvelous", "marvelous", "file_mailbox"),
    "zbrush": Soft("zbrush", "ZBrush", "zb", "ZBrush", "zbrush", "tcp_json", {"action": "ping"}),
    "mari": Soft("mari", "Mari", "mari", "Mari", "mari", "tcp_json", {"action": "ping"}),
}
# Reserved prefixes, no node in V1 (02 §1).
RESERVED_PREFIXES: tuple[str, ...] = ("ps", "ue")


def get(soft: str) -> Soft:
    """The soft *soft* (id, or its constants / launcher key). ValueError when unknown."""
    key = str(soft or "").strip()
    found = SOFTS.get(key.lower())
    if found is None:
        for candidate in SOFTS.values():
            if key in (candidate.dcc_key, candidate.launcher_key):
                found = candidate
                break
    if found is None:
        found = _extension(key.lower())
    if found is None:
        raise ValueError(f"logiciel inconnu `{soft}` ({', '.join(SOFTS)}, ou un bridge d'extension valide)")
    return found


def port_range(soft: str) -> range:
    """The ports the bridge of *soft* may listen on (empty when unknown)."""
    spec = get(soft)
    if spec.extension:
        from flux_flows.bridges import extension  # noqa: PLC0415  <import cycle: extension needs softs>

        ext = cast("extension.Extension", extension.get(spec.soft))
        return cast("extension.BridgeManifest", ext.manifest).ports

    base, count = plugged_ports().settings.dcc_port_ranges().get(spec.dcc_key, (0, 0))
    return range(base, base + count)


def _extension(soft: str) -> Soft | None:
    from flux_flows.bridges import extension  # noqa: PLC0415  <import cycle: extension needs softs>

    ext = extension.get(soft)
    if ext is None or ext.manifest is None:
        return None

    manifest = ext.manifest
    ping = {"cmd": "ping"} if manifest.transport == "tcp_json" else {}
    return Soft(manifest.soft, manifest.label, manifest.prefix, f"ext:{manifest.soft}", "", manifest.transport,
                ping, extension=True, mailbox=manifest.mailbox)
