"""Vigila los dispositivos del computador y avisa al programa.

* Salidas de audio: al enchufar/desenchufar audífonos en el jack, un controlador USB, un
  parlante Bluetooth o una pantalla HDMI, Windows agrega o quita esa salida y puede
  cambiar la predeterminada.
* Unidades: memorias USB y discos externos que se conectan o se quitan.

IMPORTANTE: para saber qué salidas hay, se LEE el registro de dispositivos de audio de
Windows (HKLM\\...\\MMDevices\\Audio\\Render). No se abre ningún dispositivo ni se usa
PortAudio, así que revisar cada pocos segundos no interrumpe ni afecta el audio que
está sonando (la versión anterior consultaba la tarjeta y podía causar cortes).
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

from PySide6.QtCore import QObject, QStorageInfo, QTimer, Signal

_RENDER_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render"
_PKEY_DESC = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"      # «Altavoces», «Headphones», «Línea»…
_PKEY_IFACE = "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"     # «Realtek(R) Audio», «DDJ-400»…
_DEVICE_STATE_ACTIVE = 1


def active_outputs() -> list[SimpleNamespace]:
    """Salidas de audio activas según Windows: [ns(id, name, is_default)].
    La predeterminada es la que tiene la marca «Role:0» (consola) más reciente."""
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:
        return []
    out = []
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _RENDER_KEY, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
    except OSError:
        return []
    with root:
        i = 0
        while True:
            try:
                dev_id = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(root, dev_id) as k:
                    state = winreg.QueryValueEx(k, "DeviceState")[0]
                    if state != _DEVICE_STATE_ACTIVE:
                        continue
                    try:
                        role = bytes(winreg.QueryValueEx(k, "Role:0")[0])
                    except OSError:
                        role = b""
                    with winreg.OpenKey(k, "Properties") as props:
                        desc = _read(winreg, props, _PKEY_DESC)
                        iface = _read(winreg, props, _PKEY_IFACE)
                name = f"{desc} ({iface})" if desc and iface else (desc or iface or dev_id)
                out.append(SimpleNamespace(id=dev_id, name=name, role=role, is_default=False))
            except OSError:
                continue
    with_role = [d for d in out if d.role]
    if with_role:
        # SYSTEMTIME: año, mes, día de la semana, día, hora, minuto, segundo, ms (WORD c/u)
        import struct
        def when(d):
            try:
                y, mo, _dw, da, h, mi, s, ms = struct.unpack("<8H", d.role[:16])
                return (y, mo, da, h, mi, s, ms)
            except struct.error:
                return (0,)
        max(with_role, key=when).is_default = True
    return out


def _read(winreg, key, name: str) -> str:
    try:
        v = winreg.QueryValueEx(key, name)[0]
        return v if isinstance(v, str) else ""
    except OSError:
        return ""


def mounted_drives() -> dict[str, str]:
    """{raíz: nombre visible} de las unidades listas (C:\\, D:\\, memorias USB…)."""
    out = {}
    for v in QStorageInfo.mountedVolumes():
        if not v.isValid() or not v.isReady():
            continue
        root = v.rootPath()
        out[root] = v.displayName() or root
    return out


class DeviceWatcher(QObject):
    outputs_changed = Signal(object)            # lista de ns(name, is_default) de salidas activas
    drives_changed = Signal(list, list)         # unidades agregadas, quitadas ("nombre|raíz")

    def __init__(self, interval_ms: int = 3000, parent=None):
        super().__init__(parent)
        self._sig = None
        self._drives = mounted_drives()
        self.timer = QTimer(self, interval=interval_ms)
        self.timer.timeout.connect(self.poll)

    def start(self) -> None:
        self.timer.start()
        self.poll()

    def poll(self) -> None:
        self._check_drives()
        try:
            outs = active_outputs()
        except Exception as exc:  # nunca dejar que el vigilante afecte al programa
            print("[dispositivos]", exc)
            return
        sig = tuple(sorted((d.name, d.is_default) for d in outs))
        if sig != self._sig:
            self._sig = sig
            self.outputs_changed.emit(outs)

    def _check_drives(self) -> None:
        now = mounted_drives()
        added = [r for r in now if r not in self._drives]
        removed = [r for r in self._drives if r not in now]
        if added or removed:
            names = {**self._drives, **now}
            self._drives = now
            self.drives_changed.emit([f"{names[r]}|{r}" for r in added], [f"{names[r]}|{r}" for r in removed])
