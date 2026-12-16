"""Vigila los dispositivos del computador y avisa a todas las pestañas.

* Salidas de audio: al enchufar/desenchufar audífonos en el jack, un controlador USB, un
  parlante Bluetooth o una pantalla HDMI, Windows agrega o quita esa salida y puede
  cambiar la predeterminada. Se detecta con la lista de "loopback" de WASAPI (cada salida
  activa tiene una), sin interrumpir el audio que está sonando.
* Unidades: memorias USB y discos externos que se conectan o se quitan.

Revisa cada 3 s, en segundo plano, y nunca mientras se graba o hay un diálogo abierto
(PortAudio no admite usarse desde dos hilos a la vez).
"""
from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import QObject, QStorageInfo, QTimer, Signal
from PySide6.QtWidgets import QApplication

from ..recording.capture import list_loopback_devices


def mounted_drives() -> dict[str, str]:
    """{raíz: nombre visible} de las unidades listas (C:\\, D:\\, memorias USB…)."""
    out = {}
    for v in QStorageInfo.mountedVolumes():
        if not v.isValid() or not v.isReady():
            continue
        root = v.rootPath()
        name = v.displayName() or root
        out[root] = name
    return out


class DeviceWatcher(QObject):
    outputs_changed = Signal(object)            # lista de CaptureDevice (salidas activas)
    drives_changed = Signal(list, list)         # unidades agregadas, quitadas (raíces)
    _listed = Signal(object)

    def __init__(self, busy: Callable[[], bool], interval_ms: int = 3000, parent=None):
        super().__init__(parent)
        self.busy = busy
        self._listing = False
        self._sig = None
        self._drives = mounted_drives()
        self._listed.connect(self._on_listed)
        self.timer = QTimer(self, interval=interval_ms)
        self.timer.timeout.connect(self.poll)

    def start(self) -> None:
        self.timer.start()
        self.poll(force=True)

    def poll(self, force: bool = False) -> None:
        self._check_drives()
        if self._listing or (not force and self.busy()):
            return
        if not force and (QApplication.activeModalWidget() is not None
                          or QApplication.activePopupWidget() is not None):
            return
        self._listing = True

        def work():
            try:
                devs = list_loopback_devices()
            except Exception:
                devs = []
            self._listed.emit(devs)

        threading.Thread(target=work, daemon=True, name="device-watch").start()

    def _on_listed(self, devs) -> None:
        self._listing = False
        sig = tuple(sorted((d.name, d.is_default, d.channels, d.sample_rate) for d in devs))
        if sig != self._sig:
            self._sig = sig
            self.outputs_changed.emit(devs)

    def _check_drives(self) -> None:
        now = mounted_drives()
        added = [r for r in now if r not in self._drives]
        removed = [r for r in self._drives if r not in now]
        if added or removed:
            names = {**self._drives, **now}
            self._drives = now
            self.drives_changed.emit([f"{names[r]}|{r}" for r in added], [f"{names[r]}|{r}" for r in removed])
