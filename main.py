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


def _install_crash_log() -> None:
    """Si el programa se cierra de golpe, deja el motivo en %APPDATA%\\GrabaDeck\\crash.log
    (incluidos fallos de librerías nativas de audio, que no muestran error en consola)."""
    import faulthandler
    import traceback
    from grabadeck.paths import data_dir
    log = open(data_dir() / "crash.log", "a", encoding="utf-8", buffering=1)
    log.write("\n=== inicio de GrabaDeck ===\n")
    faulthandler.enable(file=log, all_threads=True)

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log.write(text)
        sys.__excepthook__(exc_type, exc, tb)
    sys.excepthook = hook
    globals()["_crash_log_file"] = log   # mantener el archivo abierto


def _app_icon() -> QIcon:
    """Ícono de la ventana y de la barra de tareas. Se arma con PNG (Qt los lee siempre); el
    .ico necesita un complemento que a veces no llega al ejecutable y Windows muestra un
    ícono genérico."""
    icon = QIcon()
    folder = resource_path("assets")
    for n in (16, 24, 32, 48, 64, 128):
        f = folder / f"icon_{n}.png"
        if f.exists():
            icon.addFile(str(f))
    for name in ("icon.png", "logo.png", "icon.ico"):
        f = folder / name
        if f.exists():
            icon.addFile(str(f))
    return icon


def _load_spanish(app) -> None:
    """Textos de Qt en español («Buscar en», «Nombre», «Guardar», «Cancelar»…)."""
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    from grabadeck.paths import resource_path
    folders = [QLibraryInfo.path(QLibraryInfo.TranslationsPath), str(resource_path("translations"))]
    app._translators = []
    for name in ("qtbase_es", "qt_es"):
        for folder in folders:
            tr = QTranslator(app)
            if tr.load(name, folder):
                app.installTranslator(tr)
                app._translators.append(tr)
                break
    QLocale.setDefault(QLocale(QLocale.Spanish, QLocale.Colombia))


def main() -> int:
    _install_crash_log()
    if sys.platform == "win32":
        try:  # icono propio en la barra de tareas
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GrabaDeck.App")
        except Exception:
            pass
    # Diálogos de archivo de Qt (con el tema oscuro) en vez de los nativos de Windows: el
    # nativo carga extensiones del Explorador (OneDrive, antivirus, compresores…) dentro del
    # programa y alguna puede cerrarlo de golpe.
    QApplication.setAttribute(Qt.AA_DontUseNativeDialogs, True)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    _load_spanish(app)
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
    app.setStyleSheet(STYLESHEET)
    app.setWindowIcon(_app_icon())
    win = MainWindow(Settings())
    win.show()
    win.fit_to_screen()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
