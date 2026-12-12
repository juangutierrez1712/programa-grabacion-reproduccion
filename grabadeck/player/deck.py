"""Un deck de reproducción: posición, play/pausa, CUE, 8 HOT CUEs, jog y tempo.

Los métodos de control se llaman desde el hilo de la interfaz; ``render`` se
llama desde el hilo de audio. Las operaciones son asignaciones simples (atómicas
bajo el GIL), y la carga de pista se protege con un candado.
"""
from __future__ import annotations

import threading
from typing import Optional

import numpy as np

N_HOTCUES = 8


class Deck:
    def __init__(self, index: int, sample_rate: int):
        self.index = index
        self.sr = sample_rate
        self.audio: Optional[np.ndarray] = None
        self.path: str = ""
        self.title: str = ""
        self.artist: str = ""
        self.pos: float = 0.0          # en muestras (fraccional)
        self.playing = False
        self.volume = 1.0
        self.tempo = 1.0               # factor de velocidad (varispeed)
        self.bend = 0.0
        self.cue_point: float = 0.0
        self.hotcues: list[Optional[float]] = [None] * N_HOTCUES   # en segundos
        self.ended = False
        self.peak = 0.0
        self._preview: Optional[str] = None   # "cue" o "hotcueN" mientras se mantiene pulsado
        self._preview_return = 0.0
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ estado
    @property
    def loaded(self) -> bool:
        return self.audio is not None

    @property
    def duration_s(self) -> float:
        return 0.0 if self.audio is None else len(self.audio) / self.sr

    @property
    def position_s(self) -> float:
        return self.pos / self.sr

    def at_cue(self) -> bool:
        return self.loaded and abs(self.pos - self.cue_point) < self.sr * 0.02

    # ------------------------------------------------------------------ carga
    def load(self, audio: np.ndarray, path: str, title: str = "", artist: str = "",
             cue_s: float = 0.0, hotcues: Optional[list] = None) -> None:
        with self._lock:
            self.playing = False
            self.audio = audio
            self.path, self.title, self.artist = path, title, artist
            self.cue_point = cue_s * self.sr
            self.pos = self.cue_point
            self.hotcues = list(hotcues or [None] * N_HOTCUES)[:N_HOTCUES]
            self.hotcues += [None] * (N_HOTCUES - len(self.hotcues))
            self.ended = False
            self._preview = None

    def change_sample_rate(self, new_sr: int) -> None:
        """Remuestrea la pista cargada cuando la nueva salida usa otra frecuencia."""
        with self._lock:
            if new_sr == self.sr:
                return
            ratio = new_sr / self.sr
            if self.audio is not None:
                import soxr
                self.audio = np.ascontiguousarray(
                    soxr.resample(self.audio, self.sr, new_sr, quality="HQ"), dtype=np.float32)
            self.pos *= ratio
            self.cue_point *= ratio
            self._preview_return *= ratio
            self.sr = new_sr

    def eject(self) -> None:
        with self._lock:
            self.playing = False
            self.audio = None
            self.path = self.title = self.artist = ""
            self.pos = 0.0

    # ------------------------------------------------------------------ transporte
    def play(self) -> None:
        if self.loaded:
            if self.ended or self.pos >= len(self.audio) - 1:
                self.pos = self.cue_point
            self.ended = False
            self.playing = True
            self._preview = None  # pulsar PLAY durante una vista previa la "fija"

    def pause(self) -> None:
        self.playing = False

    def toggle_play(self) -> None:
        if self.playing:
            self.pause()
        else:
            self.play()

    def seek(self, seconds: float) -> None:
        if self.loaded:
            self.pos = float(np.clip(seconds * self.sr, 0, len(self.audio) - 1))
            self.ended = False

    # ------------------------------------------------------------------ CUE (estilo CDJ)
    def cue_press(self) -> None:
        if not self.loaded:
            return
        if self.playing:
            self.playing = False
            self.pos = self.cue_point
        else:
            if not self.at_cue():
                self.cue_point = self.pos            # fijar nuevo punto CUE
            self._preview = "cue"
            self._preview_return = self.cue_point
            self.playing = True

    def cue_release(self) -> None:
        if self._preview == "cue":
            self.playing = False
            self.pos = self._preview_return
            self._preview = None

    # ------------------------------------------------------------------ HOT CUES
    def hotcue_press(self, i: int) -> str:
        """Devuelve 'set' si se creó el hot cue o 'jump' si se saltó a él."""
        if not self.loaded or not (0 <= i < N_HOTCUES):
            return ""
        if self.hotcues[i] is None:
            self.hotcues[i] = self.pos / self.sr
            return "set"
        self.pos = self.hotcues[i] * self.sr
        self.ended = False
        if not self.playing:
            self._preview = f"hotcue{i}"
            self._preview_return = self.pos
            self.playing = True
        return "jump"

    def hotcue_release(self, i: int) -> None:
        if self._preview == f"hotcue{i}":
            self.playing = False
            self.pos = self._preview_return
            self._preview = None

    def hotcue_clear(self, i: int) -> None:
        if 0 <= i < N_HOTCUES:
            self.hotcues[i] = None

    # ------------------------------------------------------------------ jog
    def jog(self, delta: int, mode: str = "bend") -> None:
        """delta: ticks relativos del jog (+ adelante, - atrás)."""
        if not self.loaded:
            return
        if mode == "search":
            self.seek(self.position_s + delta * 0.25)
        elif self.playing:
            k = 0.004 if mode == "bend" else 0.02
            self.bend = float(np.clip(self.bend + delta * k, -0.9, 0.9))
        else:
            self.seek(self.position_s + delta * (0.0025 if mode == "scratch" else 0.01))

    # ------------------------------------------------------------------ audio
    def render(self, n: int) -> np.ndarray:
        out = np.zeros((n, 2), dtype=np.float32)
        if not self.playing or self.audio is None:
            self.peak *= 0.8
            return out
        with self._lock:
            audio = self.audio
            if audio is None:
                return out
            length = len(audio)
            rate = self.tempo * (1.0 + self.bend)
            self.bend *= 0.85
            if abs(self.bend) < 1e-4:
                self.bend = 0.0
            if abs(rate - 1.0) < 1e-6 and float(self.pos).is_integer():
                p = int(self.pos)
                chunk = audio[p:p + n]
                out[: len(chunk)] = chunk
                self.pos = p + len(chunk)
            else:
                idx = self.pos + np.arange(n) * rate
                valid = idx < length - 1
                idx = idx[valid]
                i0 = idx.astype(np.int64)
                frac = (idx - i0)[:, None].astype(np.float32)
                out[: len(idx)] = audio[i0] * (1 - frac) + audio[i0 + 1] * frac
                self.pos = float(self.pos + n * rate)
            if self.pos >= length - 1:
                self.pos = float(length - 1)
                self.playing = False
                self.ended = True
                self._preview = None
        out *= self.volume
        self.peak = max(float(np.max(np.abs(out))) if out.size else 0.0, self.peak * 0.8)
        return out
