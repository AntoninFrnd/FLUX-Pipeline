"""Ask FLUX without freezing the program: FLUX may need its main thread to answer."""

# The classes of Qt are not typed, see qt.py.
# pyright: reportUntypedBaseClass=false, reportUnknownMemberType=false, reportUnknownVariableType=false

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from dcc.flux_client import FluxError
from dcc.flux_window.qt import QtCore


class Background(QtCore.QObject):
    """Runs questions in threads and gives their answers back in the main thread."""

    # Emitted from the thread, received in the main one: Qt carries it over.
    _answered = QtCore.Signal(str, int, object, object)

    def __init__(self, on_error: Callable[[str], None]) -> None:
        super().__init__()
        self._on_error = on_error
        self._asked: dict[str, int] = {}
        self._answered.connect(self._receive)

    def ask(self, topic: str, question: Callable[[], Any], show: Callable[[Any], None]) -> None:
        """Run *question* in a thread, then *show* its answer; a newer question on *topic* drops the older one."""
        number = self._asked.get(topic, 0) + 1
        self._asked[topic] = number

        def run() -> None:
            try:
                answer = question()
            except FluxError as exc:
                self._answered.emit(topic, number, self._on_error, str(exc))
                return
            self._answered.emit(topic, number, show, answer)

        threading.Thread(target=run, daemon=True).start()

    def _receive(self, topic: str, number: int, show: Callable[[Any], None], answer: object) -> None:
        if self._asked[topic] == number:
            show(answer)
