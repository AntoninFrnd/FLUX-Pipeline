"""The Importer tab: everything an asset or a shot has published, one line per format."""

# The classes of Qt are not typed, see qt.py.
# pyright: reportUntypedBaseClass=false, reportUnknownMemberType=false, reportUnknownVariableType=false

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from dcc.flux_window.advanced_tab import AdvancedTab
from dcc.flux_window.exchange import ImportLine
from dcc.flux_window.qt import QtCore, QtWidgets

_COLUMNS = ("Publié", "Format", "Version")
_FIRST_COLUMN_WIDTH = 240


class ImportTab(QtWidgets.QWidget):
    """Pick a line, import it."""

    def __init__(self, advanced: AdvancedTab, on_import: Callable[[str], None]) -> None:
        super().__init__()
        self._advanced = advanced
        self._on_import = on_import
        self._lines: list[ImportLine] = []

        self._table: Any = QtWidgets.QTreeWidget()
        self._table.setHeaderLabels(_COLUMNS)
        self._table.setRootIsDecorated(False)
        self._table.setColumnWidth(0, _FIRST_COLUMN_WIDTH)
        self._table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self._table.itemSelectionChanged.connect(self._select)
        self._table.itemDoubleClicked.connect(self._import)

        self._button: Any = QtWidgets.QPushButton("Importer")
        self._button.setObjectName("main")
        self._button.clicked.connect(self._import)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self._table)
        layout.addWidget(self._button)

        advanced.version.currentIndexChanged.connect(self._show_version)
        self.show_lines([])

    def show_lines(self, lines: list[ImportLine]) -> None:
        """Replace the list, with its first line ready to import."""
        self._lines = lines
        self._table.clear()
        for line in lines:
            self._table.addTopLevelItem(QtWidgets.QTreeWidgetItem([line.label, line.format, line.shown_version]))

        self._button.setEnabled(bool(lines))
        if lines:
            self._table.setCurrentItem(self._table.topLevelItem(0))
        else:
            self._advanced.show_versions([])

    def set_busy(self, busy: bool) -> None:
        """No second import while one runs."""
        self._button.setEnabled(not busy and bool(self._lines))

    def _selected(self) -> ImportLine | None:
        row: int = self._table.indexOfTopLevelItem(self._table.currentItem())
        return self._lines[row] if row >= 0 else None

    def _select(self) -> None:
        line = self._selected()
        if line is not None:
            self._advanced.show_versions(list(line.versions))

    def _show_version(self) -> None:
        line, version = self._selected(), self._advanced.version.currentText()
        if line is not None and version in line.versions:
            self._table.currentItem().setText(2, version)

    def _import(self) -> None:
        line = self._selected()
        if line is not None and self._button.isEnabled():
            self._on_import(line.path_of(self._advanced.version.currentText()))
