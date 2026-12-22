"""Motor de audio: mezcla los dos decks (volumen + crossfader) y los envía a la tarjeta.

La salida es configurable: cualquier dispositivo de Windows (altavoces del PC,
la tarjeta de sonido integrada del controlador DJ, una interfaz externa...) y el
par de canales donde se envía la mezcla (1-2, 3-4, ...). Los controladores
Pioneer suelen exponer la salida MASTER en 1-2 y los AUDÍFONOS en 3-4.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np

from .deck import Deck

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - sin PortAudio
    sd = None

# Orden de preferencia de las API de audio de Windows
_API_ORDER = {"Windows WASAPI": 0, "Windows DirectSound": 1, "MME": 2, "Windows WDM-KS": 3}
_DJ_HINTS = ("ddj", "pioneer", "rekordbox", "serato", "flx", "xdj")


@dataclass
class OutputDevice:
    label: str          # identificador estable: "Nombre (API)"
    name: str
    api: str
    index: int
    channels: int
    sample_rate: int

    @property
    def is_dj(self) -> bool:
        return any(h in self.name.lower() for h in _DJ_HINTS)

    @property
    def is_default(self) -> bool:
        return self.index == default_output_index()

    def display(self, show_api: bool = True) -> str:
        from ..devices import pretty
        api = self.api.replace("Windows ", "")
        extra = f"{self.channels} canales"
        if self.is_default:
            extra += " · predeterminada"
        return f"{pretty(self.name)}  [{api} · {extra}]" if show_api else f"{pretty(self.name)}  ·  {extra}"


def default_output_index():
    """Salida predeterminada ACTUAL de Windows, preferiblemente en WASAPI (la que cambia sola
    cuando se conectan audífonos, un parlante Bluetooth, etc.)."""
    if sd is None:
        return None
    try:
        for api in sd.query_hostapis():
            if api["name"] == "Windows WASAPI" and api.get("default_output_device", -1) >= 0:
                return api["default_output_device"]
        return sd.default.device[1]
    except Exception:
        return None


def default_output_name() -> str:
    idx = default_output_index()
    try:
        return sd.query_devices(idx)["name"] if idx is not None and idx >= 0 else ""
    except Exception:
        return ""


def refresh_devices() -> None:
    """Vuelve a leer la lista de dispositivos (p. ej. tras conectar el controlador).
    Solo debe llamarse sin ningún stream abierto."""
    if sd is None:
        return
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


def list_output_devices() -> list[OutputDevice]:
    if sd is None:
        return []
    devices: list[OutputDevice] = []
    try:
        for i, d in enumerate(sd.query_devices()):
            if d["max_output_channels"] < 2:
                continue
            api = sd.query_hostapis(d["hostapi"])["name"]
            devices.append(OutputDevice(f"{d['name']} ({api})", d["name"], api, i,
                                        int(d["max_output_channels"]), int(d["default_samplerate"])))
    except Exception:
        pass
    devices.sort(key=lambda o: (not o.is_dj, _API_ORDER.get(o.api, 9), o.name.lower()))
    return devices


def find_device(label: str) -> Optional[OutputDevice]:
    return next((d for d in list_output_devices() if d.label == label), None) if label else None


class AudioEngine:
    def __init__(self, device: str = "", channel_offset: int = 0, sample_rate: Optional[int] = None):
        self.device_name = device
        self.channel_offset = int(channel_offset)
        self.sr = int(sample_rate or self._default_rate(device))
        self.decks = [Deck(0, self.sr), Deck(1, self.sr)]
        self.crossfader = 0.5   # 0 = A, 1 = B
        self.master = 1.0
        self.stream = None
        self.out_channels = 2
        self.error = ""

    def _device_index(self, name: str):
        dev = find_device(name)
        return dev.index if dev else None

    def _default_rate(self, name: str) -> int:
        if sd is None:
            return 48000
        try:
            idx = self._device_index(name)
            info = sd.query_devices(idx if idx is not None else default_output_index(), "output")
            return int(info["default_samplerate"])
        except Exception:
            return 48000

    # ------------------------------------------------------------------ apertura
    BLOCK = 1024          # ~21 ms a 48 kHz: margen para que la interfaz nunca corte el audio
    LATENCY = 0.05        # 50 ms: estable en portátiles y tarjetas USB (DDJ), respuesta inmediata al oído

    def _open(self, index, rate: int, channels: int, extra=None) -> None:
        self.stream = sd.OutputStream(
            samplerate=rate, channels=channels, dtype="float32", blocksize=self.BLOCK,
            latency=self.LATENCY, device=index, callback=self._callback, extra_settings=extra)
        self.stream.start()

    @staticmethod
    def _wasapi_auto_convert():
        """WASAPI en modo compartido solo acepta el número de canales y la frecuencia del
        dispositivo, salvo que se pida la conversión automática de Windows."""
        try:
            return sd.WasapiSettings(auto_convert=True)
        except Exception:
            return None

    def start(self) -> bool:
        if sd is None:
            self.error = "sounddevice/PortAudio no disponible: no hay salida de audio."
            return False
        self.error = ""
        dev = find_device(self.device_name)
        if dev is None:     # «Predeterminada de Windows»: la que Windows tenga activa ahora mismo
            idx = default_output_index()
            dev = next((d for d in list_output_devices() if d.index == idx), None)
        index = dev.index if dev else None
        max_ch = dev.channels if dev else 2
        if self.channel_offset + 2 > max_ch:
            self.channel_offset = 0
        need = max(2, self.channel_offset + 2)
        is_wasapi = dev is not None and dev.api == "Windows WASAPI"
        auto = self._wasapi_auto_convert() if is_wasapi else None
        # Orden de intentos (el primero que funcione):
        #  1) todos los canales del dispositivo (p. ej. 4 en el DDJ) a la frecuencia actual, con conversión
        #  2) lo mismo a la frecuencia propia del dispositivo (sin conversión)
        #  3) solo los canales necesarios
        dev_rate = dev.sample_rate if dev else self.sr
        attempts = []
        for ch in dict.fromkeys([max(max_ch, need), need]):
            if auto is not None:
                attempts.append((ch, self.sr, auto))
            attempts.append((ch, dev_rate, None))
            if dev_rate != self.sr:
                attempts.append((ch, self.sr, None))
        last_exc = None
        for ch, rate, extra in attempts:
            try:
                self._open(index, rate, ch, extra)
                self.out_channels = ch
                if rate != self.sr:
                    self._change_rate(rate)
                return True
            except Exception as exc:
                last_exc = exc
                self.stream = None
        name = dev.name if dev else "predeterminada"
        self.error = f"No se pudo abrir la salida de audio «{name}»: {last_exc}"
        return False

    def stop(self) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def set_output(self, device_label: str, channel_offset: int = 0) -> bool:
        """Cambia la salida en caliente. Si falla, vuelve a la anterior."""
        prev = (self.device_name, self.channel_offset)
        self.stop()
        self.device_name, self.channel_offset = device_label, int(channel_offset)
        if self.start():
            return True
        err = self.error
        self.device_name, self.channel_offset = prev
        self.start()
        self.error = err
        return False

    def _change_rate(self, new_sr: int) -> None:
        for d in self.decks:
            d.change_sample_rate(new_sr)
        self.sr = new_sr

    # ------------------------------------------------------------------ mezcla
    def gains(self) -> tuple[float, float]:
        x = min(max(self.crossfader, 0.0), 1.0)
        # curva de potencia constante, con zona plana en el centro (como un mixer DJ)
        ga = 1.0 if x <= 0.5 else math.cos((x - 0.5) * math.pi)
        gb = 1.0 if x >= 0.5 else math.cos((0.5 - x) * math.pi)
        return ga, gb

    def _callback(self, outdata, frames, time_info, status):  # hilo de audio
        try:
            ga, gb = self.gains()
            mix = self.decks[0].render(frames) * ga + self.decks[1].render(frames) * gb
            mix *= self.master
            np.clip(mix, -1.0, 1.0, out=mix)
            if outdata.shape[1] == 2:
                outdata[:] = mix
            else:
                outdata.fill(0)
                o = self.channel_offset
                outdata[:, o:o + 2] = mix
        except Exception:
            outdata.fill(0)


def active_output_name(engine: "AudioEngine") -> str:
    """Nombre del dispositivo por el que está sonando el motor ahora."""
    dev = find_device(engine.device_name)
    return dev.name if dev else default_output_name()
