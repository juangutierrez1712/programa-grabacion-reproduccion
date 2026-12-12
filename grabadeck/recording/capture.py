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

TEST_SOURCE = "▶ Fuente de prueba: simular desde un archivo de audio…"


@dataclass
class CaptureDevice:
    name: str
    index: int
    channels: int
    sample_rate: int
    is_default: bool = False


def list_loopback_devices() -> list[CaptureDevice]:
    devices: list[CaptureDevice] = []
    if pyaudio is None:
        return devices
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
    devices.sort(key=lambda d: not d.is_default)
    return devices


class CaptureBackend:
    """Interfaz común: entrega bloques float32 (frames x canales) en ``self.queue``."""

    sample_rate: int = 48000
    channels: int = 2

    def __init__(self):
        self.queue: "queue.Queue[np.ndarray]" = queue.Queue()
        self.error: Optional[str] = None

    def start(self) -> None: ...
    def stop(self) -> None: ...


class WasapiLoopbackBackend(CaptureBackend):
    BLOCK = 1024

    def __init__(self, device_name: str = ""):
        super().__init__()
        if pyaudio is None:
            raise RuntimeError("PyAudioWPatch no está instalado (solo funciona en Windows).")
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
        self.sample_rate = int(info["defaultSampleRate"])
        self.channels = max(1, int(info["maxInputChannels"]))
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
        block = np.frombuffer(in_data, dtype=np.float32).reshape(-1, self.channels).copy()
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

    def _keepalive_cb(self, in_data, frame_count, time_info, status):
        return (bytes(frame_count * self._ka_channels * 4), pyaudio.paContinue)

    def start(self) -> None:
        idx = self._find_render_device()
        if idx is not None:
            try:
                info = self._pa.get_device_info_by_index(idx)
                self._ka_channels = max(1, min(2, int(info["maxOutputChannels"])))
                self._keepalive = self._pa.open(
                    format=pyaudio.paFloat32, channels=self._ka_channels,
                    rate=int(info["defaultSampleRate"]), output=True, output_device_index=idx,
                    frames_per_buffer=self.BLOCK, stream_callback=self._keepalive_cb)
            except Exception as exc:
                print("[captura] keep-alive no disponible:", exc)
                self._keepalive = None
        self._last_t = None
        self._stream = self._pa.open(
            format=pyaudio.paFloat32, channels=self.channels, rate=self.sample_rate,
            input=True, input_device_index=int(self.device["index"]),
            frames_per_buffer=self.BLOCK, stream_callback=self._callback)
        self._stream.start_stream()

    def stop(self) -> None:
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
