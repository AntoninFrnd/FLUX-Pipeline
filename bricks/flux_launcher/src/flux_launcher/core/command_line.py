"""How a DCC is started: its environment cleaned of the launcher's own runtime, its cmd.exe line, safe quoting.

Pure rules; starting the process is infrastructure/detached_process.py.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

# Variables the launcher's own runtime sets that must not reach a DCC. A PyInstaller bundle sets PYTHON*,
# _MEIPASS and SSL_CERT_*; the Microsoft Store Python sets PYTHONUSERBASE, so Houdini (also Python 3.13)
# would import the pip usd-core pxr instead of its own and break every LOP stage. An antivirus sets
# SSLKEYLOGFILE in FLUX only: Maya's OpenSSL dies on it ("no OPENSSL_Applink") at its first secure connection.
LEAKING_VARIABLES: tuple[str, ...] = (
    "_MEIPASS",
    "_MEIPASS2",
    "_PYI_ARCHIVE_FILE",
    "_PYI_APPLICATION_HOME_DIR",
    "PYINSTALLER_RESET_ENVIRONMENT",
    "PYTHONHOME",
    "PYTHONPATH",
    "PYTHONSTARTUP",
    "PYTHONEXECUTABLE",
    "PYTHONDONTWRITEBYTECODE",
    "PYTHONNOUSERSITE",
    "PYTHONHASHSEED",
    "PYTHONUSERBASE",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "SSLKEYLOGFILE",
    "LD_LIBRARY_PATH",
    "DYLD_LIBRARY_PATH",
)

# Characters cmd.exe still reads inside double quotes: a quote ends the quoting (then & | > run more
# commands) and %VAR% is expanded. Refused in launch arguments (security S4).
_CMD_UNSAFE_CHARACTERS: tuple[str, ...] = ('"', "%", "\n", "\r")


class UnsafeArgumentError(ValueError):
    """A launch argument holds a character cmd.exe would interpret."""


def clean_environment(environ: Mapping[str, str], windows: bool) -> dict[str, str]:
    """A copy of *environ* a DCC can start with, as from the Start menu.

    On Windows HOME is dropped too: only a dev shell sets it, and Houdini then reads its prefs from
    $HOME/houdiniX.Y instead of Documents, so shelves, desktops and HDAs never load.
    """
    environment = dict(environ)

    for variable in LEAKING_VARIABLES:
        environment.pop(variable, None)

    if windows:
        environment.pop("HOME", None)

    return environment


def cmd_quoted(value: str) -> str:
    """*value* double-quoted for cmd.exe; raises UnsafeArgumentError when it could escape the quotes."""
    if any(character in value for character in _CMD_UNSAFE_CHARACTERS):
        raise UnsafeArgumentError(f"unsafe character in launch argument: {value!r}")
    return f'"{value}"'


def start_command(arguments: Sequence[str]) -> str:
    """The cmd.exe line that starts *arguments* as a process of its own.

    `start` reparents the DCC away from the launcher, so closing FLUX (taskkill /T on its tree) never
    kills an open Maya with unsaved work; the empty "" is start's window title.
    """
    quoted = [cmd_quoted(argument) for argument in arguments]
    return 'start "" ' + " ".join(quoted)
