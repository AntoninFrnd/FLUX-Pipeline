"""The Avancé tab: what the two others decide alone, for the special cases."""

# The classes of Qt are not typed, see qt.py.
# pyright: reportUntypedBaseClass=false, reportUnknownMemberType=false, reportUnknownVariableType=false

from __future__ import annotations

from typing import Any

from dcc.flux_window.host import Host
from dcc.flux_window.qt import QtObject, QtWidgets

_LAST_FRAME = 1_000_000
_MAYA_MODES = (("Importer", "import"), ("Référence", "reference"), ("Proxy USD", "proxy"))


class AdvancedTab(QtWidgets.QWidget):
    """Version and mode of an import, variant and frames of an export."""

    def __init__(self, host: Host) -> None:
        super().__init__()
        self.version: Any = QtWidgets.QComboBox()

        self._mode: Any = QtWidgets.QComboBox()
        for label, mode in _MAYA_MODES:
            self._mode.addItem(label, mode)

        self._variant: Any = QtWidgets.QLineEdit()
        self._variant.setPlaceholderText("main")

        first, last = host.frame_range()
        self._first = _frame_box(first)
        self._last = _frame_box(last)

        importing = QtWidgets.QGroupBox("Importer")
        import_form = QtWidgets.QFormLayout(importing)
        import_form.addRow("Version", self.version)
        # Houdini chooses the node from the network that is open.
        if host.software == "maya":
            import_form.addRow("Mode", self._mode)

        exporting = QtWidgets.QGroupBox("Exporter")
        export_form = QtWidgets.QFormLayout(exporting)
        export_form.addRow("Variante", self._variant)
        export_form.addRow("Première image", self._first)
        export_form.addRow("Dernière image", self._last)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(importing)
        layout.addWidget(exporting)
        layout.addStretch(1)

    @property
    def mode(self) -> str:
        """How Maya brings the file in."""
        return self._mode.currentData()

    @property
    def variant(self) -> str:
        """The variant to publish, "" for the default one."""
        return self._variant.text().strip()

    @property
    def frames(self) -> tuple[int, int]:
        """First and last frame of an animated export."""
        return self._first.value(), self._last.value()

    def set_variant(self, variant: str) -> None:
        """Take the variant of the open scene."""
        self._variant.setText(variant)

    def show_versions(self, versions: list[str]) -> None:
        """The versions of the picked line, the current one first."""
        self.version.clear()
        self.version.addItems(versions)


def _frame_box(frame: int) -> QtObject:
    box: Any = QtWidgets.QSpinBox()
    box.setRange(-_LAST_FRAME, _LAST_FRAME)
    box.setValue(frame)
    return box
