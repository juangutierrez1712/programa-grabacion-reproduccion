"""Ventana principal con las pestañas Reproducción y Playlists."""
from __future__ import annotations

from PySide6.QtWidgets import (QApplication, QFrame, QLabel, QMainWindow, QScrollArea,
                               QStatusBar, QTabWidget)

from .. import APP_NAME, __version__
from ..settings import Settings
from .player_tab import PlayerTab
from .playlists_tab import PlaylistsTab


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        from . import file_dialogs
        file_dialogs.configure(settings)      # las ventanas de archivo recuerdan la última carpeta
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1360, 860)
        self.tabs = QTabWidget()
        self.player = PlayerTab(settings)
        self.playlists = PlaylistsTab(self.player.store, self.player)
        # Cada pestaña va en un área desplazable: si la pantalla es más chica que el
        # contenido aparecen barras de desplazamiento en vez de salirse de la pantalla.
        self._pages = {}
        for tab, label in ((self.player, "♫  Reproducción"), (self.playlists, "☰  Playlists")):
            area = QScrollArea()
            area.setWidget(tab)
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.NoFrame)
            self._pages[area] = tab
            self.tabs.addTab(area, label)
        # la perilla BROWSE navega la pestaña visible (Playlists o Reproducción)
        self.player.browse_provider = lambda: self.playlists if self.current_page() is self.playlists else None
        self.player.manage_playlists.connect(lambda: self.show_page(self.playlists))
        self.setCentralWidget(self.tabs)
        self.setStatusBar(QStatusBar())
        for tab in (self.player, self.playlists):
            tab.status_message.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self._fit_layout()
        self.player.start()
        # vigilante común de dispositivos: audífonos, controlador, HDMI, Bluetooth, memorias USB
        from .device_watcher import DeviceWatcher
        self.devices = DeviceWatcher(parent=self)
        self.devices.outputs_changed.connect(self.player.on_system_outputs_changed)
        self.devices.drives_changed.connect(self.player.library.on_drives_changed)
        self.devices.start()

    def current_page(self):
        return self._pages.get(self.tabs.currentWidget())

    def show_page(self, page) -> None:
        for area, tab in self._pages.items():
            if tab is page:
                self.tabs.setCurrentWidget(area)

    def _fit_layout(self) -> None:
        """Evita que textos largos (títulos, nombres de dispositivos, avisos) hagan la
        ventana más ancha que la pantalla: se recortan y las listas desplegables se
        ajustan al espacio disponible."""
        from PySide6.QtWidgets import QComboBox
        from .theme import shrinkable
        P, L = self.player, self.playlists
        for dw in P.deck_widgets:
            shrinkable(dw.title, dw.artist, dw.queue_label, *[lb for lb in dw.findChildren(QLabel)
                                                              if lb.text().startswith("Pads:")])
        shrinkable(P.midi_label, P.out_info, P.library.source_label, *P.mini_info)
        shrinkable(L.now_label, L.pl_title, L.pl_info, L.mix_info)
        for combo in self.findChildren(QComboBox):
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
            combo.setMinimumWidth(min(combo.minimumWidth(), 160))
        # recalcular todos los layouts con los nuevos mínimos
        from PySide6.QtWidgets import QWidget

        def invalidate(layout):       # también los layouts anidados (Qt guarda su tamaño en caché)
            layout.invalidate()
            for i in range(layout.count()):
                sub = layout.itemAt(i).layout()
                if sub is not None:
                    invalidate(sub)
        for wd in [self] + self.findChildren(QWidget):
            if wd.layout() is not None:
                invalidate(wd.layout())

    def fit_to_screen(self) -> None:
        """Tamaño inicial según la pantalla real (portátil o monitor grande)."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        w = min(1500, int(avail.width() * 0.94))
        h = min(950, int(avail.height() * 0.92))
        self.resize(w, h)
        self.move(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2)
        if avail.width() < 1500 or avail.height() < 900:
            self.showMaximized()

    def closeEvent(self, ev):
        self.devices.timer.stop()
        self.player.shutdown()
        self.settings.save()
        ev.accept()
