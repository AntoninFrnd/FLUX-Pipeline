"""MachineSwitches: the switches of this machine, saved in its prefs and applied to the environment the pipe reads.

A value saved here goes to the environment at once and again at every start. A var already set when the process
started (dev .bat, CI) wins at start; a value saved here wins after that, and clearing it brings the launch value back.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from flux_runtime.logs import get_logger

from flux_settings.core.errors import SettingError
from flux_settings.core.ports import EffectiveValue, Environment, MachinePrefs
from flux_settings.core.switches import SWITCHES, Switch, check_value, env_text, known_switches

PREFS_KEY = "advanced_switches"

# Where the effective value of a switch comes from, as the settings page shows it.
SOURCE_PAGE = "page"
SOURCE_LAUNCH = "lancement"
SOURCE_DEFAULT = "defaut"

log = get_logger(__name__)


@dataclass(frozen=True)
class MachineSwitches:
    """Read, save and apply the switches of this machine."""

    prefs: MachinePrefs
    environment: Environment
    # Env vars set when the process started, kept across calls by the caller.
    launch_environment: dict[str, str]
    effective_value: EffectiveValue

    def apply_saved(self) -> list[str]:
        """At start: put the saved switches in the environment, unless set at launch. Returns the names applied."""
        for switch in SWITCHES.values():
            if switch.env in self.environment:
                self.launch_environment[switch.env] = self.environment[switch.env]

        applied: list[str] = []
        for name, value in self.saved().items():
            switch = SWITCHES[name]
            if switch.env in self.launch_environment:
                continue
            try:
                checked = check_value(name, value)
            except SettingError as exc:
                log.warning("Saved switch %s ignored: %s", name, exc)
                continue
            if checked is None:
                continue
            self.environment[switch.env] = env_text(switch.kind, checked)
            applied.append(name)
        return applied

    def saved(self) -> dict[str, object]:
        """The values saved in the prefs, known switches only."""
        return known_switches(self.prefs.get(PREFS_KEY))

    def read(self) -> dict[str, dict[str, object]]:
        """{name: {"value", "saved", "env", "source"}} for every switch."""
        saved = self.saved()
        states: dict[str, dict[str, object]] = {}
        for name, switch in SWITCHES.items():
            states[name] = {
                "value": self.effective_value(name),
                "saved": saved.get(name),
                "env": switch.env,
                "source": self._source(name, switch, saved),
            }
        return states

    def save(self, values: Mapping[str, object]) -> dict[str, dict[str, object]]:
        """Save and apply *values* ({name: value, or None to go back to the default}); returns the new states.

        Raises SettingError before anything changes when one value is refused.
        """
        checked = {name: check_value(name, value) for name, value in values.items()}

        saved = self.saved()
        for name, value in checked.items():
            switch = SWITCHES[name]
            if value is None:
                saved.pop(name, None)
                self._restore_launch_value(switch.env)
            else:
                saved[name] = value
                self.environment[switch.env] = env_text(switch.kind, value)

        self.prefs.set(PREFS_KEY, saved)
        log.info("Advanced switches saved: %s", saved)
        return self.read()

    def _source(self, name: str, switch: Switch, saved: dict[str, object]) -> str:
        if name in saved and self.environment.get(switch.env) == _saved_text(name, switch, saved[name]):
            return SOURCE_PAGE
        if switch.env in self.launch_environment:
            return SOURCE_LAUNCH
        return SOURCE_DEFAULT

    def _restore_launch_value(self, env: str) -> None:
        if env in self.launch_environment:
            self.environment[env] = self.launch_environment[env]
        else:
            self.environment.pop(env, None)


def _saved_text(name: str, switch: Switch, value: object) -> str | None:
    """The env text of a saved value, None when the prefs hold a value the switch refuses."""
    try:
        checked = check_value(name, value)
    except SettingError:
        return None
    return None if checked is None else env_text(switch.kind, checked)
