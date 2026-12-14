"""Captura del audio del sistema (WASAPI loopback) y fuente de prueba desde archivo.

Calidad: se captura en el formato nativo del mezclador de Windows (normalmente
float 32 bits a 48 kHz). No hay remuestreo ni conversión: lo que suena es lo que
se guarda, bit a bit.

Detalle importante de WASAPI loopback: cuando NO suena nada, Windows deja de
entregar paquetes. Para que el detector "vea" los silencios entre canciones,
(1) se reproduce silencio digital en el mismo dispositivo (keep-alive) y
(2) se rellenan con ceros los huecos medidos con el reloj.
"""
from __future__ import annotations

import queue
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

try:  # Solo Windows
    import pyaudiowpatch as pyaudio  # type: ignore
except Exception:  # pragma: no cover
    pyaudio = None

# PortAudio (dentro de PyAudioWPatch) NO admite que dos hilos lo inicien, consulten o
# cierren a la vez: hacerlo cierra el programa sin mensaje. Todo acceso pasa por este candado.
_PA_LOCK = threading.RLock()

TEST_SOURCE = "@test"          # fuente de prueba (simular desde archivo); ya no aparece en la lista
DEFAULT_SOURCE = "@default"    # seguir la salida predeterminada de Windows
PLAYER_SOURCE = "@player"      # la misma salida que usa la pestaña Reproducción
_DJ_HINTS = ("ddj", "pioneer", "rekordbox", "serato", "flx", "xdj")


@dataclass
class CaptureDevice:
    name: str
    index: int
    channels: int
    sample_rate: int
    is_default: bool = False

    @property
    def is_dj(self) -> bool:
        return any(h in self.name.lower() for h in _DJ_HINTS)

    @property
    def output_name(self) -> str:
        """Nombre del dispositivo de salida al que corresponde este loopback."""
        return self.name.replace(" [Loopback]", "")


def list_loopback_devices() -> list[CaptureDevice]:
    devices: list[CaptureDevice] = []
    if pyaudio is None:
        return devices
    with _PA_LOCK:
        return _list_loopback_locked()


def _list_loopback_locked() -> list[CaptureDevice]:
    devices: list[CaptureDevice] = []
    p = pyaudio.PyAudio()
    try:
        default_name = ""
        try:
            default_name = p.get_default_wasapi_loopback()["name"]
        except Exception:
            pass
        for info in p.get_loopback_device_info_generator():
            devices.append(CaptureDevice(
                name=info["name"], index=int(info["index"]),
                channels=int(info["maxInputChannels"]), sample_rate=int(info["defaultSampleRate"]),
                is_default=info["name"] == default_name,
            ))
    finally:
        p.terminate()
    devices.sort(key=lambda d: (not d.is_dj, not d.is_default, d.name.lower()))
    return devices


def resolve_source(choice: str, devices: list[CaptureDevice], player_output: str = "") -> Optional[CaptureDevice]:
    """Convierte la opción elegida (dispositivo concreto, predeterminada o la de Reproducción)
    en un dispositivo loopback real, según lo que está conectado AHORA."""
    if not devices:
        return None
    default = next((d for d in devices if d.is_default), devices[0])
    if choice == PLAYER_SOURCE:
        if not player_output:
            return default
        low = player_output.lower()
        return next((d for d in devices if d.output_name.lower() == low), None) or \
            next((d for d in devices if low in d.output_name.lower() or d.output_name.lower() in low), None)
    if choice in ("", DEFAULT_SOURCE):
        return default
    return next((d for d in devices if d.name == choice), None)


class CaptureBackend:
    """Interfaz común: entrega bloques float32 (frames x canales) en ``self.queue``."""

    sample_rate: int = 48000
    channels: int = 2
    device_label: str = ""

    @property
    def has_keepalive(self) -> bool:
        """True si el flujo nunca se detiene en silencio (así una pausa larga = dispositivo perdido)."""
        return False

    def __init__(self):
        self.queue: "queue.Queue[np.ndarray]" = queue.Queue()
        self.error: Optional[str] = None

    def start(self) -> None: ...
    def stop(self) -> None: ...


class WasapiLoopbackBackend(CaptureBackend):
    BLOCK = 1024

    def __init__(self, device_name: str = "", channel_offset: int = 0):
        super().__init__()
        if pyaudio is None:
            raise RuntimeError("PyAudioWPatch no está instalado (solo funciona en Windows).")
        with _PA_LOCK:
            self._init_locked(device_name, channel_offset)

    def _init_locked(self, device_name: str, channel_offset: int) -> None:
        self._pa = pyaudio.PyAudio()
        info = None
        if device_name:
            for d in self._pa.get_loopback_device_info_generator():
                if d["name"] == device_name:
                    info = d
                    break
        if info is None:
            info = self._pa.get_default_wasapi_loopback()
        self.device = info
        self.device_label = info["name"]
        self.sample_rate = int(info["defaultSampleRate"])
        self.in_channels = max(1, int(info["maxInputChannels"]))
        # En dispositivos de 4+ canales (p. ej. DDJ: 1-2 MASTER, 3-4 AUDÍFONOS) se graba solo un par.
        self.offset = int(channel_offset) if self.in_channels > 2 and channel_offset + 2 <= self.in_channels else 0
        self.channels = 2 if self.in_channels >= 2 else 1
        self._stream = None
        self._keepalive = None
        self._last_t: Optional[float] = None
        self._lock = threading.Lock()

    def _find_render_device(self) -> Optional[int]:
        target = self.device["name"].replace(" [Loopback]", "")
        for i in range(self._pa.get_device_count()):
            d = self._pa.get_device_info_by_index(i)
            if d["maxOutputChannels"] > 0 and d["name"] == target and \
                    self._pa.get_host_api_info_by_index(d["hostApi"])["type"] == pyaudio.paWASAPI:
                return i
        return None

    def _callback(self, in_data, frame_count, time_info, status):
        now = time.monotonic()
        block = np.frombuffer(in_data, dtype=np.float32).reshape(-1, self.in_channels)
        block = block[:, self.offset:self.offset + self.channels].copy()
        with self._lock:
            # Solo sin keep-alive: un retraso normal del sistema (jitter) nunca debe
            # convertirse en ceros dentro de la música, por eso el umbral es alto.
            if self._last_t is not None and self._keepalive is None:
                gap = now - self._last_t - frame_count / self.sample_rate
                if gap > 0.5:  # Windows no entregó audio: era silencio
                    missing = int(gap * self.sample_rate)
                    self.queue.put(np.zeros((missing, self.channels), dtype=np.float32))
            self._last_t = now
        self.queue.put(block)
        return (None, pyaudio.paContinue)

    @property
    def has_keepalive(self) -> bool:
        return self._keepalive is not None

    def _keepalive_cb(self, in_data, frame_count, time_info, status):
        return (bytes(frame_count * self._ka_channels * 4), pyaudio.paContinue)

    def start(self) -> None:
        with _PA_LOCK:
            self._start_locked()

    def _start_locked(self) -> None:
        idx = self._find_render_device()
        if idx is not None:
            info = self._pa.get_device_info_by_index(idx)
            max_out = max(1, int(info["maxOutputChannels"]))
            # WASAPI exige el número de canales del dispositivo (p. ej. 2, 4, 6 u 8):
            # se prueba primero el suyo y luego los más comunes.
            last_exc = None
            for ch in dict.fromkeys([max_out, 2, 8, 6, 4, 1]):
                if ch > max_out:
                    continue
                try:
                    self._ka_channels = ch
                    self._keepalive = self._pa.open(
                        format=pyaudio.paFloat32, channels=ch,
                        rate=int(info["defaultSampleRate"]), output=True, output_device_index=idx,
                        frames_per_buffer=self.BLOCK, stream_callback=self._keepalive_cb)
                    break
                except Exception as exc:
                    last_exc = exc
                    self._keepalive = None
            if self._keepalive is None:
                print("[captura] keep-alive no disponible:", last_exc)
        self._last_t = None
        self._stream = self._pa.open(
            format=pyaudio.paFloat32, channels=self.in_channels, rate=self.sample_rate,
            input=True, input_device_index=int(self.device["index"]),
            frames_per_buffer=self.BLOCK, stream_callback=self._callback)
        self._stream.start_stream()

    def stop(self) -> None:
        with _PA_LOCK:
            self._stop_locked()

    def _stop_locked(self) -> None:
        for s in (self._stream, self._keepalive):
            if s is not None:
                try:
                    s.stop_stream()
                    s.close()
                except Exception:
                    pass
        self._stream = self._keepalive = None
        try:
            self._pa.terminate()
        except Exception:
            pass


class FileSimulationBackend(CaptureBackend):
    """Simula la captura leyendo un archivo en tiempo real (o acelerado).

    Útil para probar/ajustar el detector sin reproducir música en el sistema.
    """

    def __init__(self, path: str | Path, speed: float = 1.0, block: int = 1024):
        super().__init__()
        import soundfile as sf
        self._sf = sf.SoundFile(str(path))
        self.sample_rate = self._sf.samplerate
        self.channels = self._sf.channels
        self.speed = max(0.1, speed)
        self.block = block
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.finished = threading.Event()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="sim-capture")
        self._thread.start()

    def _run(self) -> None:
        period = self.block / self.sample_rate / self.speed
        t0 = time.monotonic()
        n = 0
        while not self._stop.is_set():
            data = self._sf.read(self.block, dtype="float32", always_2d=True)
            if len(data) == 0:
                # al final del archivo, seguir entregando silencio (como haría el sistema)
                data = np.zeros((self.block, self.channels), dtype=np.float32)
            self.queue.put(data)
            n += 1
            delay = t0 + n * period - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        self._sf.close()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)


def is_windows() -> bool:
    return sys.platform == "win32"
