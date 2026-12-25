"""Show USD files in 3D, in the usdview of Houdini reduced to its image and its timeline.

    python scene_view.py        then one file per line on the standard input

A shot plays through its camera, an asset turns under the mouse. FLUX starts this in the Python of Houdini and keeps
it: one window is built out of sight, and each file that comes shows in it at once. Closing the window only hides it
and lets go of the scene; the program ends with FLUX. The image follows the files: a new publish appears by itself.

It knows nothing of FLUX. F11 shows the panels of usdview; its settings on this machine are neither read nor written.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import traceback
from collections.abc import Callable

if hasattr(os, "add_dll_directory"):
    os.add_dll_directory(os.environ["HB"])

from pxr import Sdf, Usd, UsdGeom, UsdImagingGL, UsdRender, Usdviewq
from pxr.Usdviewq import appController as usdview  # noqa: N813
from pxr.Usdviewq.qt import QtCore, QtGui, QtWidgets
from renderman_preview import preview_renderman_looks

FOLLOW_EVERY_MS = 1000


class SceneWindow(QtWidgets.QMainWindow):
    """The window of usdview, which hides where it would close."""

    hidden = QtCore.Signal()

    def __init__(self, _close: Callable[[], None]) -> None:
        super().__init__()

    def show(self) -> None:
        # usdview shows its window as soon as it is built, still empty: it warms up out of sight.
        self.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
        super().show()

    def appear(self) -> None:
        """Come to the front, from hidden, minimized or behind."""
        if self.testAttribute(QtCore.Qt.WA_DontShowOnScreen):
            self.hide()
            self.setAttribute(QtCore.Qt.WA_DontShowOnScreen, False)
        self.setWindowState(self.windowState() & ~QtCore.Qt.WindowMinimized)
        super().show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:  # noqa: N802  name of Qt
        event.ignore()
        self.hide()
        self.hidden.emit()


class SceneImage(usdview.StageView):
    """The image of usdview, which hands the view of a scene camera to the renderer instead of its path.

    Houdini 22 loses that path on the way: the image would stay black.
    """

    def _getRenderer(self) -> UsdImagingGL.Engine | None:  # noqa: N802  name of Pixar
        renderer = super()._getRenderer()
        if renderer:
            renderer.SetCameraPath = self._send_camera_view
        return renderer

    def _send_camera_view(self, _path: Sdf.Path) -> None:
        frustum = self._lastComputedGfCamera.frustum
        self._renderer.SetCameraState(frustum.ComputeViewMatrix(), frustum.ComputeProjectionMatrix())


class Orders(QtCore.QObject):
    """The files asked on the standard input, handed to the thread of the window."""

    asked = QtCore.Signal(str)
    ended = QtCore.Signal()

    def listen(self) -> None:
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in sys.stdin:
            self.asked.emit(line.strip())
        self.ended.emit()


class SceneViewer(Usdviewq.Launcher):
    """The usdview of Pixar, kept alive between two scenes."""

    def LaunchProcess(  # noqa: N802  name of Pixar
        self,
        arg_parse_result: argparse.Namespace,
        app: QtWidgets.QApplication,
        appController: usdview.AppController,  # noqa: N803
    ) -> None:
        self.app = app
        self.controller = appController
        self.window = appController._mainWindow
        self.dates: dict[str, float] = {}
        self.flux_is_gone = False
        self._keep_the_image_only()

        app.setQuitOnLastWindowClosed(False)
        self.window.hidden.connect(self.let_go)
        self.clock = QtCore.QTimer()
        self.clock.timeout.connect(self.follow)
        self.orders = Orders()
        self.orders.asked.connect(self.show_file)
        self.orders.ended.connect(self.end)
        self.orders.listen()
        app.exec_()

    def show_file(self, file: str) -> None:
        """Put *file* in the window, bring it to the front, and play it when it moves."""
        try:
            # Kept until the window has opened it too: its layers are read once.
            stage = Usd.Stage.Open(file, Usd.Stage.LoadNone)
            self._load(file, camera_of(stage))
            preview_renderman_looks(self.controller._dataModel.stage)
        except Exception:  # noqa: BLE001  started without a console: a message box is the only voice left
            _show_problem(file, traceback.format_exc())
            return
        self.window.setWindowTitle(os.path.basename(file))
        self.window.appear()
        self._play_or_hide_the_timeline(stage)
        self.dates = self._layer_dates()
        self.clock.start(FOLLOW_EVERY_MS)

    def follow(self) -> None:
        """Read again what changed on disk since the last look."""
        dates = self._layer_dates()
        if dates != self.dates:
            self.controller._reloadStage()
            preview_renderman_looks(self.controller._dataModel.stage)
            self.dates = self._layer_dates()

    def let_go(self) -> None:
        """Release the files of the scene: a hidden window must not keep them from being replaced."""
        self.clock.stop()
        self._load("", None)
        if self.flux_is_gone:
            self.app.quit()

    def end(self) -> None:
        """Leave, once the artist has closed the window."""
        self.flux_is_gone = True
        if not self.clock.isActive():
            self.app.quit()

    def _load(self, file: str, camera: Sdf.Path | None) -> None:
        controller = self.controller
        controller._parserData.usdFile = file
        controller._startingPrimCamera = None
        controller._startingPrimCameraPath = camera
        controller._reopenStage()

    def _keep_the_image_only(self) -> None:
        self.controller.setViewerMode(True)
        self.controller._ui.currentPathWidget.hide()
        self.window.menuBar().hide()
        self.window.statusBar().hide()
        settings = self.controller._dataModel.viewSettings
        settings.showHUD = False
        settings.showBBoxes = False

    def _play_or_hide_the_timeline(self, stage: Usd.Stage) -> None:
        ui = self.controller._ui
        moves = stage.GetEndTimeCode() > stage.GetStartTimeCode()
        for widget in ui.centralwidget.findChildren(QtWidgets.QWidget, options=QtCore.Qt.FindDirectChildrenOnly):
            if widget not in (ui.topBottomSplitter, ui.currentPathWidget):
                widget.setVisible(moves)

        play = ui.playButton
        if moves and not play.isChecked():
            play.click()

    def _layer_dates(self) -> dict[str, float]:
        paths = [layer.realPath for layer in self.controller._dataModel.stage.GetUsedLayers()]
        return {path: os.path.getmtime(path) for path in paths if os.path.isfile(path)}


def camera_of(stage: Usd.Stage) -> Sdf.Path | None:
    """The camera that the shot renders with, else its first one, else none."""
    settings = UsdRender.Settings.GetStageRenderSettings(stage)
    rendered = settings.GetCameraRel().GetTargets() if settings else []
    if rendered:
        return rendered[0]

    cameras = [prim for prim in stage.Traverse() if prim.IsA(UsdGeom.Camera)]
    return cameras[0].GetPath() if cameras else None


def main() -> None:
    """Build the window out of sight, then show the files as they are asked."""
    # As the usdview of Houdini does: without them Qt opens no window.
    QtCore.QCoreApplication.addLibraryPath(f"{os.environ['HB']}/Qt_plugins")
    os.environ["QT_QPA_FONTDIR"] = f"{os.environ['HFS']}/houdini/fonts"

    usdview.MainWindow = SceneWindow
    usdview.StageView = SceneImage
    sys.argv = ["scene_view", "--defaultsettings"]
    SceneViewer().Run()


def _show_problem(file: str, details: str) -> None:
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning, "FLUX", f"Cette scène ne s'ouvre pas en 3D :\n{file}")
    box.setDetailedText(details)
    box.exec()


if __name__ == "__main__":
    main()
