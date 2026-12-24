"""The FLUX window: pick an asset or a shot, then import what it published or publish the selection.

It opens on the task of the open scene, and asks the running FLUX for everything: names, versions, checks.
"""

# The classes of Qt are not typed, see qt.py.
# pyright: reportUntypedBaseClass=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

from __future__ import annotations

from typing import Any

from dcc import flux_client
from dcc.flux_window import exchange
from dcc.flux_window.advanced_tab import AdvancedTab
from dcc.flux_window.background import Background
from dcc.flux_window.export_tab import ExportTab
from dcc.flux_window.host import Host
from dcc.flux_window.import_tab import ImportTab
from dcc.flux_window.qt import QtCore, QtObject, QtWidgets
from dcc.flux_window.style import STYLE

_NO_BRIDGE = "FLUX n'atteint pas ce logiciel : clique sur Connect dans FLUX puis réessaie."
_SIZE = (460, 520)

# The open window: Qt deletes a window that nothing holds.
_open: dict[str, FluxWindow] = {}


def show_window(host: Host) -> FluxWindow:
    """Open the window, or open it again on the scene of now."""
    if "window" in _open:
        _open["window"].close()
    window = FluxWindow(host)
    _open["window"] = window
    window.show()
    window.load_scene()
    return window


class FluxWindow(QtWidgets.QWidget):
    """Project and entity on top, the three tabs, what happened at the bottom."""

    def __init__(self, host: Host) -> None:
        super().__init__(host.main_window(), QtCore.Qt.Window)
        self._host = host
        self._background = Background(self._fail)
        self._scene: dict[str, Any] = {}
        self._tokens: dict[str, Any] = {}
        self._entities: dict[str, exchange.Entity] = {}

        self.setWindowTitle("FLUX")
        self.setStyleSheet(STYLE)
        self.resize(*_SIZE)

        self._project: Any = QtWidgets.QComboBox()
        self._entity: Any = QtWidgets.QComboBox()
        # Typing finds an asset in a long list.
        self._entity.setEditable(True)
        self._entity.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        self._entity.completer().setFilterMode(QtCore.Qt.MatchContains)
        self._entity.completer().setCompletionMode(QtWidgets.QCompleter.PopupCompletion)

        self._advanced = AdvancedTab(host)
        self._importer = ImportTab(self._advanced, self._import)
        self._exporter = ExportTab(host, self._advanced, self._publish)
        self._tabs: Any = QtWidgets.QTabWidget()
        self._tabs.addTab(self._importer, "Importer")
        self._tabs.addTab(self._exporter, "Exporter")
        self._tabs.addTab(self._advanced, "Avancé")

        self._message: Any = QtWidgets.QLabel()
        self._message.setObjectName("message")
        self._message.setWordWrap(True)

        form = QtWidgets.QFormLayout()
        form.addRow("Projet", self._project)
        form.addRow("Asset ou plan", self._entity)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self._tabs, 1)
        layout.addWidget(self._message)

        # Only the artist's own change: filling a menu does not reload anything.
        self._project.activated.connect(self._load_project)
        self._entity.activated.connect(self._load_entity)

    def load_scene(self) -> None:
        """Show the project and the task that the open scene is named after."""
        scene_file = self._host.scene_file()
        self._say("Lecture du projet...")
        self._background.ask("project", lambda: flux_client.guess_scene(scene_file), self._show_scene)

    def event(self, event: QtObject) -> bool:
        """Coming back to the window: the selection may have changed."""
        if event.type() == QtCore.QEvent.WindowActivate:
            self._exporter.show_selection()
        return bool(super().event(event))

    # ── project and entity ───────────────────────────────────────────────────

    def _show_scene(self, scene: dict[str, Any]) -> None:
        self._scene = scene
        self._advanced.set_variant(scene["variant"])
        self._ask_tokens(scene["project"])

    def _load_project(self) -> None:
        self._ask_tokens(self._project.currentText())

    def _ask_tokens(self, project: str) -> None:
        self._background.ask("project", lambda: flux_client.read_project(project), self._show_project)

    def _show_project(self, answer: dict[str, Any]) -> None:
        project = answer["project"]
        self._project.clear()
        self._project.addItems(answer["projects"])
        self._project.setCurrentText(project)

        self._tokens = answer["tokens"]
        self._entities = exchange.list_entities(self._tokens)
        self._entity.clear()
        self._entity.addItems(list(self._entities))
        for label, entity in self._entities.items():
            if self._is_open_scene(project, entity):
                self._entity.setCurrentText(label)

        self._say("" if self._entities else "Ce projet n'a encore ni asset ni plan.")
        self._load_entity()

    def _is_open_scene(self, project: str, entity: exchange.Entity) -> bool:
        return project == self._scene["project"] and entity.items() <= self._scene.items()

    def _load_entity(self) -> None:
        entity = self._entities.get(self._entity.currentText())
        project = self._project.currentText()
        if entity is None:
            self._importer.show_lines([])
            return

        is_open = self._is_open_scene(project, entity)
        opened = (self._scene["step"], self._scene["task"]) if is_open else ("", "")
        tasks = exchange.tasks_of(self._tokens, entity)
        self._exporter.show_entity(entity, tasks, self._scene["steps"], opened)

        self._ask_files()
        if "shot" in entity:
            question = lambda: flux_client.list_elements(project, entity)  # noqa: E731
            self._background.ask("elements", question, self._exporter.show_elements)

    def _ask_files(self) -> None:
        project, entity = self._project.currentText(), self._entities[self._entity.currentText()]
        software = self._host.software

        def show(files: dict[str, Any]) -> None:
            self._importer.show_lines(exchange.import_lines(files, entity))

        self._background.ask("files", lambda: flux_client.list_files(software, project, entity), show)

    # ── import and publish ───────────────────────────────────────────────────

    def _import(self, rel_path: str) -> None:
        port = self._host.port()
        if port is None:
            self._fail(_NO_BRIDGE)
            return
        project, mode = self._project.currentText(), self._advanced.mode
        route, body = exchange.import_request(self._host.software, project, rel_path, mode, port)

        def show(_reply: dict[str, Any]) -> None:
            self._set_busy(False)
            self._say(f"Importé : {rel_path.rpartition('/')[2]}")

        self._set_busy(True)
        self._say("Import en cours...")
        self._background.ask("work", lambda: flux_client.send(route, body), show)

    def _publish(self) -> None:
        port = self._host.port()
        choice = self._exporter.choice(self._project.currentText())
        department = self._exporter.department
        problem = exchange.problem_of(self._host.software, choice, department)
        if port is None or problem:
            self._fail(problem or _NO_BRIDGE)
            return

        software = self._host.software
        self._set_busy(True)
        self._say("Publication en cours...")
        question = lambda: exchange.publish(software, choice, department, port)  # noqa: E731
        self._background.ask("work", question, self._show_answer)

    def _show_answer(self, answer: flux_client.Answer) -> None:
        self._set_busy(False)
        self._say("\n".join(answer.lines))
        if answer.needs_reason:
            self._exporter.ask_reason()
        elif answer.published:
            self._ask_files()

    def _set_busy(self, busy: bool) -> None:
        self._importer.set_busy(busy)
        self._exporter.set_busy(busy)

    def _fail(self, message: str) -> None:
        self._set_busy(False)
        self._say(message)

    def _say(self, message: str) -> None:
        self._message.setText(message)
