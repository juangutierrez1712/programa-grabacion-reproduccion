"""Ventana principal con las pestañas Grabación y Reproducción."""
from __future__ import annotations

from PySide6.QtWidgets import QMainWindow, QMessageBox, QStatusBar, QTabWidget

from .. import APP_NAME, __version__
from ..settings import Settings
from .player_tab import PlayerTab
from .playlists_tab import PlaylistsTab
from .record_tab import RecordTab


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1360, 860)
        self.tabs = QTabWidget()
        self.player = PlayerTab(settings)
        self.recorder = RecordTab(settings, lambda d, p: self.player.load_track(d, p),
                                  player_output=self._player_output_name)
        self.playlists = PlaylistsTab(self.player.store, self.player)
        self.tabs.addTab(self.recorder, "●  Grabación")
        self.tabs.addTab(self.player, "♫  Reproducción")
        self.tabs.addTab(self.playlists, "☰  Playlists")
        # la perilla BROWSE navega la pestaña visible (Playlists o Reproducción)
        self.player.browse_provider = lambda: self.playlists if self.tabs.currentWidget() is self.playlists else None
        self.player.manage_playlists.connect(lambda: self.tabs.setCurrentWidget(self.playlists))
        self.setCentralWidget(self.tabs)
        self.setStatusBar(QStatusBar())
        for tab in (self.player, self.recorder, self.playlists):
            tab.status_message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.player.start()

    def _player_output_name(self) -> str:
        """Nombre del dispositivo por el que suenan los decks ("" = predeterminado de Windows)."""
        from ..player.engine import find_device
        dev = find_device(self.player.engine.device_name)
        return dev.name if dev else ""

    def closeEvent(self, ev):
        n = self.recorder.unsaved_count()
        if n and QMessageBox.question(
                self, "Grabaciones sin guardar",
                f"Hay {n} grabación(es) sin guardar como WAV/MP3. Si sales se perderán. ¿Salir igualmente?") != QMessageBox.Yes:
            ev.ignore()
            return
        self.recorder.shutdown()
        self.player.shutdown()
        self.settings.save()
        ev.accept()
