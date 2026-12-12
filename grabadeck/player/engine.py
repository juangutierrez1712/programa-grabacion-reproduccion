"""Motor de audio: mezcla los dos decks (volumen + crossfader) y los envía a la tarjeta."""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

from .deck import Deck

try:
    import sounddevice as sd
except Exception:  # pragma: no cover - sin PortAudio
    sd = None


def list_output_devices() -> list[str]:
    if sd is None:
        return []
    names = []
    try:
        for d in sd.query_devices():
            if d["max_output_channels"] >= 2:
                api = sd.query_hostapis(d["hostapi"])["name"]
                names.append(f"{d['name']} ({api})")
    except Exception:
        pass
    return names


class AudioEngine:
    def __init__(self, device: str = "", sample_rate: Optional[int] = None):
        self.device_name = device
        self.sr = int(sample_rate or self._default_rate(device))
        self.decks = [Deck(0, self.sr), Deck(1, self.sr)]
        self.crossfader = 0.5   # 0 = A, 1 = B
        self.master = 1.0
        self.stream = None
        self.error = ""

    def _device_index(self, name: str):
        if sd is None or not name:
            return None
        for i, d in enumerate(sd.query_devices()):
            api = sd.query_hostapis(d["hostapi"])["name"]
            if f"{d['name']} ({api})" == name:
                return i
        return None

    def _default_rate(self, name: str) -> int:
        if sd is None:
            return 48000
        try:
            idx = self._device_index(name)
            info = sd.query_devices(idx if idx is not None else sd.default.device[1], "output")
            return int(info["default_samplerate"])
        except Exception:
            return 48000

    def start(self) -> bool:
        if sd is None:
            self.error = "sounddevice/PortAudio no disponible: no hay salida de audio."
            return False
        try:
            self.stream = sd.OutputStream(
                samplerate=self.sr, channels=2, dtype="float32", blocksize=512,
                latency="low", device=self._device_index(self.device_name), callback=self._callback)
            self.stream.start()
            return True
        except Exception as exc:
            self.error = f"No se pudo abrir la salida de audio: {exc}"
            self.stream = None
            return False

    def stop(self) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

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
            outdata[:] = mix
        except Exception:
            outdata.fill(0)
