"""The Exporter tab: publish the selection on a task, in USD or in a classic format."""

# The classes of Qt are not typed, see qt.py.
# pyright: reportUntypedBaseClass=false, reportUnknownMemberType=false, reportUnknownVariableType=false

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from dcc.flux_window import exchange
from dcc.flux_window.advanced_tab import AdvancedTab
from dcc.flux_window.host import Host
from dcc.flux_window.qt import QtObject, QtWidgets


class ExportTab(QtWidgets.QWidget):
    """Task, format, comment, publish."""

    def __init__(self, host: Host, advanced: AdvancedTab, on_publish: Callable[[], None]) -> None:
        super().__init__()
        self._host = host
        self._advanced = advanced
        self._entity: exchange.Entity = {}
        self._asset_steps: dict[str, str] = {}

        self._task: Any = QtWidgets.QComboBox()
        self._format: Any = QtWidgets.QComboBox()
        self._format.addItems(host.formats)
        self._element: Any = QtWidgets.QComboBox()
        self._animated: Any = QtWidgets.QCheckBox("Avec l'animation")
        self._comment: Any = QtWidgets.QLineEdit()
        self._reason: Any = QtWidgets.QLineEdit()
        self._selection: Any = QtWidgets.QLabel()
        self._button: Any = QtWidgets.QPushButton("Publier")
        self._button.setObjectName("main")

        self._form: Any = QtWidgets.QFormLayout()
        self._form.addRow("Tâche", self._task)
        self._form.addRow("Format", self._format)
        self._form.addRow("Élément", self._element)
        self._form.addRow("", self._animated)
        self._form.addRow("Sélection", self._selection)
        self._form.addRow("Commentaire", self._comment)
        self._form.addRow("Raison", self._reason)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(self._form)
        layout.addStretch(1)
        layout.addWidget(self._button)

        self._task.currentIndexChanged.connect(self._show_useful_fields)
        self._format.currentIndexChanged.connect(self._show_useful_fields)
        self._button.clicked.connect(on_publish)
        self.show_selection()
        self._show_useful_fields()

    @property
    def department(self) -> str:
        """The USD department to publish, "" for a plain file."""
        step, _task = self._step_and_task()
        if self._format.currentText() != "usd":
            return ""
        return exchange.department_of(self._entity, step, self._asset_steps)

    def show_entity(
        self, entity: exchange.Entity, tasks: dict[str, list[str]], asset_steps: dict[str, str], opened: tuple[str, str]
    ) -> None:
        """Offer the tasks of *entity*, starting on *opened*, the (step, task) of the open scene."""
        self._entity = entity
        self._asset_steps = asset_steps
        self._task.clear()
        for step, names in tasks.items():
            for name in names:
                self._task.addItem(f"{step} · {name}", (step, name))
                if (step, name) == opened:
                    self._task.setCurrentIndex(self._task.count() - 1)

        # A shot moves, an asset does not.
        self._animated.setChecked("shot" in entity)
        self._element.clear()
        self._show_useful_fields()

    def show_elements(self, names: list[str]) -> None:
        """Offer the copies of the breakdown that can be animated."""
        self._element.clear()
        self._element.addItems(names)

    def show_selection(self) -> None:
        """Say what a publish would write now."""
        names = self._host.selection()
        if not names:
            self._selection.setText("rien : toute la scène" if self._host.software == "maya" else "rien")
        elif len(names) == 1:
            self._selection.setText(names[0])
        else:
            self._selection.setText(f"{len(names)} objets")

    def ask_reason(self) -> None:
        """The check only warns: the same publish passes with a reason."""
        self._form.labelForField(self._reason).show()
        self._reason.show()
        self._reason.setFocus()
        self._button.setText("Publier quand même")

    def set_busy(self, busy: bool) -> None:
        """No second publish while one runs."""
        self._button.setEnabled(not busy)

    def choice(self, project: str) -> exchange.ExportChoice:
        """What to publish, as it is on screen."""
        step, task = self._step_and_task()
        is_animated = self._animated.isChecked() or exchange.moves_an_element(self.department)
        return exchange.ExportChoice(
            project=project,
            entity=self._entity,
            step=step,
            task=task,
            format=self._format.currentText(),
            variant=self._advanced.variant,
            element=self._element.currentText() if exchange.moves_an_element(self.department) else "",
            frames=self._advanced.frames if is_animated else None,
            comment=self._comment.text().strip(),
            reason=self._reason.text().strip(),
            selection=self._host.selection(),
            usd_nodes=self._host.usd_nodes(),
        )

    def _step_and_task(self) -> tuple[str, str]:
        return self._task.currentData() or ("", "")

    def _show_useful_fields(self) -> None:
        department = self.department
        self._show_row(self._element, exchange.moves_an_element(department))
        # A department knows by itself whether it moves.
        self._animated.setVisible(not department and exchange.can_be_animated(self._format.currentText()))

        # A reason answers one refusal.
        self._reason.clear()
        self._show_row(self._reason, False)
        self._button.setText("Publier")

    def _show_row(self, field: QtObject, visible: bool) -> None:
        field.setVisible(visible)
        self._form.labelForField(field).setVisible(visible)
