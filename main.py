"""Punto de entrada de GrabaDeck.  Ejecutar:  python main.py"""
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from grabadeck import APP_NAME
from grabadeck.paths import resource_path
from grabadeck.settings import Settings
from grabadeck.ui.main_window import MainWindow
from grabadeck.ui.theme import STYLESHEET, dark_palette


def main() -> int:
    if sys.platform == "win32":
        try:  # icono propio en la barra de tareas
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GrabaDeck.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
    app.setStyleSheet(STYLESHEET)
    icon = resource_path("assets", "icon.ico")
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    win = MainWindow(Settings())
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
