# dcc/api.py — the one door from features/ to the DCC drivers (bricks step 5).
#
# Features and flux_flows never import dcc.<soft>.* themselves (import-linter contract
# features-reach-dcc-through-api). Every driver is resolved at call time, by name:
#   * a broken or missing driver only fails the call that needs it, not the feature import;
#   * tests that patch dcc.<soft>.<module>.<name> still hit the patched object.
# Private helpers of the drivers are crossed here, inside the dcc package, never from outside.
# The USD block (features.usd_assembler) is quarantined and keeps its own dcc.texture_publish
# import until the USD rewrite.

from __future__ import annotations

import importlib
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # Types only: the driver itself is still loaded at call time.
    from dcc.houdini.client import HoudiniClient

# An HDA builder takes the .hda path and returns its report ({"ok": bool, "error": str, ...}).
HdaBuilder = Callable[[str], dict[str, object]]

# ── autostart / bridge install, per DCC key (config dcc_paths keys) ───────────


def autostart(dcc_key: str) -> ModuleType:
    """dcc.<dcc_key>.autostart: install / uninstall / is_installed / get_startup_file of a DCC."""
    return importlib.import_module(f"dcc.{dcc_key}.autostart")


def startup_files(dcc_key: str) -> list[Path]:
    """Shared startup scripts of a DCC that may hold a FLUX block (maya, nuke, mari; else [])."""
    mod = autostart(dcc_key)
    if dcc_key == "maya":
        app_dir = mod._get_maya_app_dir()
        return list(mod._discover_startup_files(app_dir)) if app_dir is not None else []
    if dcc_key == "nuke":
        return [mod._nuke_home() / "init.py", mod._nuke_home() / "menu.py"]
    if dcc_key == "mari":
        return [d / mod._INIT_NAME for d in mod._scripts_dirs()]
    return []


def zbrush_data_dirs() -> list[Path]:
    """The ZBrush data folders found on this machine (one per installed version)."""
    return autostart("zbrush")._find_zbrush_data_dirs()


def marvelous_pylib_dir() -> Path:
    return autostart("marvelous").pylib_dir()


def unreal_engine_association(exe: str) -> str:
    return autostart("unreal").engine_association(exe)


# ── Houdini ───────────────────────────────────────────────────────────────────


def houdini_client() -> HoudiniClient:
    """The shared client of the live Houdini session (run / is_connected)."""
    return importlib.import_module("dcc.houdini.client").houdini_client


def houdini_session(port: int) -> HoudiniClient:
    """A client bound to one Houdini port."""
    return importlib.import_module("dcc.houdini.client").HoudiniClient(port=port)


def houdini_hda_builder(module: str, func: str) -> HdaBuilder:
    """dcc.houdini.hda.<module>.<func>, e.g. ("flux_render_hda", "build_hda")."""
    return getattr(importlib.import_module(f"dcc.houdini.hda.{module}"), func)


def houdini_hda_build_code(module: str, hda_path: str) -> str:
    """The hython script that builds the HDA of dcc.houdini.hda.<module> at hda_path."""
    return importlib.import_module(f"dcc.houdini.hda.{module}")._build_code(hda_path)


def houdini_hda_module_functions(module: str) -> str:
    """The PythonModule source of dcc.houdini.hda.<module>."""
    return importlib.import_module(f"dcc.houdini.hda.{module}").MODULE_FUNCTIONS


# ── Substance Painter presets ─────────────────────────────────────────────────


def painter_bundled_presets() -> list[str]:
    return importlib.import_module("dcc.substance_painter.presets").bundled_presets()


def painter_installed_presets() -> list[Path]:
    return importlib.import_module("dcc.substance_painter.presets").find_installed_presets()


def painter_remove_presets() -> list[str]:
    return importlib.import_module("dcc.substance_painter.presets").remove_presets()


# ── user folders ──────────────────────────────────────────────────────────────


def documents_dir() -> Path:
    """The user's real Documents folder (OneDrive / school redirects handled)."""
    return importlib.import_module("dcc.user_dirs").documents_dir()


# ── what a DCC needs to import the package ────────────────────────────────────


def import_root() -> Path:
    """The folder a DCC must have on its sys.path to import dcc.<soft>.<module>."""
    return Path(__file__).resolve().parents[1]


# ── running instances of a DCC ────────────────────────────────────────────────


class InstanceLostError(RuntimeError):
    """The instance chosen in FLUX was closed and several others run: FLUX will not guess."""


def scan_instances(dcc: str) -> list[dict[str, Any]]:
    """The running instances of a DCC (Maya, Houdini...), one record per port, lowest port first."""
    return importlib.import_module("core.dcc_instances").scan_instances(dcc)


def resolve_instance_port(dcc: str, instances: list[dict[str, Any]] | None = None) -> int:
    """The port of the instance chosen in FLUX, else of the only one running; InstanceLostError when unsure."""
    dcc_instances = importlib.import_module("core.dcc_instances")
    try:
        return dcc_instances.resolve_port(dcc, instances=instances)
    except dcc_instances.InstanceLostError as exc:
        raise InstanceLostError(str(exc)) from exc


def instance_context(dcc: str, port: int) -> dict[str, Any]:
    """{"scene", "selection"} of one running instance, empty when it does not answer."""
    return importlib.import_module("core.dcc_context").instance_context(dcc, port)


# ── flux_flows: bridges, sessions and DCC nodes (bricks step 6) ─────
# Forwards take the driver's own arguments (*args, **kwargs) and resolve it at call time:
# its signature and defaults stay written once, in the driver.


def _driver(module: str) -> ModuleType:
    return importlib.import_module(f"dcc.{module}")


def send_json_line(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.json_bridge.send_json_line."""
    return _driver("json_bridge").send_json_line(*args, **kwargs)


def maya_send_command(*args: object, **kwargs: object) -> str | None:
    """Same arguments as dcc.maya.maya_connection.send_command_direct."""
    return _driver("maya.maya_connection").send_command_direct(*args, **kwargs)


def maya_export_command(*args: object, **kwargs: object) -> str:
    """Same arguments as dcc.maya.maya_export_client._build_command."""
    return _driver("maya.maya_export_client")._build_command(*args, **kwargs)


def maya_import(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.maya.maya_hub.import_into_maya."""
    return _driver("maya.maya_hub").import_into_maya(*args, **kwargs)


def maya_update_imports(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.maya.maya_hub.update_imports."""
    return _driver("maya.maya_hub").update_imports(*args, **kwargs)


def houdini_export_scene(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.houdini.houdini_export.export_scene."""
    return _driver("houdini.houdini_export").export_scene(*args, **kwargs)


def houdini_export_via_node(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.houdini.houdini_export.export_via_node."""
    return _driver("houdini.houdini_export").export_via_node(*args, **kwargs)


def houdini_cook_rop(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.houdini.houdini_export.cook_rop."""
    return _driver("houdini.houdini_export").cook_rop(*args, **kwargs)


def houdini_set_rop_output(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.houdini.houdini_export.set_rop_output."""
    return _driver("houdini.houdini_export").set_rop_output(*args, **kwargs)


def houdini_create_import_node(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.houdini.houdini_import.create_import_node."""
    return _driver("houdini.houdini_import").create_import_node(*args, **kwargs)


def houdini_import_into_lop(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.houdini.houdini_import.import_into_lop."""
    return _driver("houdini.houdini_import").import_into_lop(*args, **kwargs)


def marvelous_call(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.marvelous.client.call."""
    return _driver("marvelous.client").call(*args, **kwargs)


def marvelous_heartbeat(*args: object, **kwargs: object) -> dict[str, Any] | None:
    """Same arguments as dcc.marvelous.client.heartbeat."""
    return _driver("marvelous.client").heartbeat(*args, **kwargs)


def marvelous_mailbox_dir(*args: object, **kwargs: object) -> Path:
    """Same arguments as dcc.marvelous.client.mailbox_dir."""
    return _driver("marvelous.client").mailbox_dir(*args, **kwargs)


def publish_from_nuke(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.nuke.nuke_publish.publish_from_nuke."""
    return _driver("nuke.nuke_publish").publish_from_nuke(*args, **kwargs)


def publish_painter(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.substance_painter.substance_export.publish_painter."""
    return _driver("substance_painter.substance_export").publish_painter(*args, **kwargs)


def publish_designer(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.substance_designer.designer_export.publish_designer."""
    return _driver("substance_designer.designer_export").publish_designer(*args, **kwargs)


def publish_marvelous(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.marvelous.marvelous_export.publish_marvelous."""
    return _driver("marvelous.marvelous_export").publish_marvelous(*args, **kwargs)


def publish_zbrush(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.zbrush.zbrush_export.publish_zbrush."""
    return _driver("zbrush.zbrush_export").publish_zbrush(*args, **kwargs)


def publish_mari(*args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as dcc.mari.mari_export.publish_mari."""
    return _driver("mari.mari_export").publish_mari(*args, **kwargs)


def nuke_script_save_code(*args: object, **kwargs: object) -> str:
    """Same arguments as dcc.nuke.nuke_publish.build_script_save_code."""
    return _driver("nuke.nuke_publish").build_script_save_code(*args, **kwargs)


def nuke_write_export_code(*args: object, **kwargs: object) -> str:
    """Same arguments as dcc.nuke.nuke_publish.build_write_export_code."""
    return _driver("nuke.nuke_publish").build_write_export_code(*args, **kwargs)


def nuke_read_node_code(*args: object, **kwargs: object) -> str:
    """Same arguments as dcc.nuke.nuke_import.build_read_node_code."""
    return _driver("nuke.nuke_import").build_read_node_code(*args, **kwargs)


def maya_export_envelope(result_path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """(logs, errors) written by a Maya export at result_path."""
    return _driver("maya.maya_export_client")._read_envelope(result_path)


def maya_hub_error() -> type[Exception]:
    """The error the Maya hub raises (import / update)."""
    return _driver("maya.maya_hub").MayaHubError


def bridge_secret() -> str:
    """The shared secret the extension bridges check before running code."""
    return _driver("bridge_secret").get_secret()


def nuke_default_write_colorspace() -> str:
    return _driver("nuke.nuke_publish").DEFAULT_WRITE_COLORSPACE


# Soft key -> (client module, client class); Marvelous and ZBrush are handled apart below.
_SOFT_CLIENTS = {
    "painter": ("substance_painter.client", "SubstancePainterClient"),
    "designer": ("substance_designer.client", "SubstanceDesignerClient"),
    "mari": ("mari.client", "MariClient"),
    "nuke": ("nuke.client", "NukeClient"),
}


def soft_client(soft: str, port: int | None) -> Any:  # noqa: ANN401 - six client classes, no shared base yet
    """The bridge client of a soft (painter, designer, mari, zbrush, marvelous, nuke) on port.

    Raises KeyError for an unknown soft.
    """
    if soft == "marvelous":
        return _driver("marvelous.client").marvelous_client
    if soft == "zbrush":
        client_module = _driver("zbrush.client")
        return client_module.ZBrushClient(port=port or client_module.ZBRUSH_BRIDGE_PORT)
    module, class_name = _SOFT_CLIENTS[soft]
    return getattr(_driver(module), class_name)(port=port)


def zbrush_release(timeout: float) -> None:
    """Let go of the shared ZBrush client (cleanup after a publish)."""
    _driver("zbrush.client").zbrush_client.release(timeout=timeout)


# Soft key -> module that builds its texture / garment export config.
_EXPORT_CONFIG_MODULES = {
    "painter": "substance_painter.substance_export",
    "designer": "substance_designer.designer_export",
    "marvelous": "marvelous.marvelous_export",
}


def export_config(soft: str, *args: object, **kwargs: object) -> dict[str, Any]:
    """Same arguments as build_export_config of the painter, designer or marvelous driver."""
    return _driver(_EXPORT_CONFIG_MODULES[soft]).build_export_config(*args, **kwargs)
