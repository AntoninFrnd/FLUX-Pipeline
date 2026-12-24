"""The Qt of the program: PySide6, or PySide2 in Maya 2024."""

from __future__ import annotations

from importlib import import_module
from importlib.util import find_spec
from typing import Any

_BINDING = "PySide6" if find_spec("PySide6") else "PySide2"

# Any: each program ships its own Qt, and FLUX itself installs none.
QtCore: Any = import_module(f"{_BINDING}.QtCore")
QtWidgets: Any = import_module(f"{_BINDING}.QtWidgets")
QtObject = Any
