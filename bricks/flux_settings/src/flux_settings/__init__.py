"""flux_settings: the switches of one machine and the editable part of a project's project.json.

Public names are re-exported here; the layers below are the brick's own business.
"""

from flux_settings.core.errors import SettingError
from flux_settings.core.ports import EffectiveValue, Environment, MachinePrefs, ProjectFiles
from flux_settings.core.project_settings import PROJECT_KEYS
from flux_settings.core.switches import SWITCHES, Switch, SwitchValue, check_value, env_text, known_switches
from flux_settings.services.machine_switches import PREFS_KEY, MachineSwitches
from flux_settings.services.project_settings import ProjectSettings

__all__ = [
    "PREFS_KEY",
    "PROJECT_KEYS",
    "SWITCHES",
    "EffectiveValue",
    "Environment",
    "MachinePrefs",
    "MachineSwitches",
    "ProjectFiles",
    "ProjectSettings",
    "SettingError",
    "Switch",
    "SwitchValue",
    "check_value",
    "env_text",
    "known_switches",
]
