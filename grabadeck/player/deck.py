"""Un deck de reproducción: posición, play/pausa, CUE, 8 HOT CUEs, jog y tempo.

Los métodos de control se llaman desde el hilo de la interfaz; ``render`` se
llama desde el hilo de audio. Las operaciones son asignaciones simples (atómicas
bajo el GIL), y la carga de pista se protege con un candado.
"""
from __future__ import annotations

import threading
import time
from typing import Optional

import numpy as np

N_HOTCUES = 16          # 1-8: pads del controlador y clic · 9-16: solo clic
N_PHYSICAL_HOTCUES = 8  # pads físicos del DDJ en modo HOT CUE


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
        self.scrubbing = False
        self.scrub_was_playing = False
        self.scrub_target = 0.0
        self.scrub_source = ""
        self.scrub_touched = 0.0
        self._scrub_rate = 0.0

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
            # Si el jog o la onda estaban en pleno "scrubbing" (basta un roce del jog), se
            # termina primero; si no, al terminar devolvería el deck a pausa y PLAY se perdería.
            self._finish_scrub()
            if self.ended or self.pos >= len(self.audio) - 1:
                self.pos = self.cue_point
            self.ended = False
            self.playing = True
            self._preview = None  # pulsar PLAY durante una vista previa la "fija"

    def pause(self) -> None:
        self._finish_scrub()
        self._preview = None
        self.playing = False

    @property
    def is_playing(self) -> bool:
        """Estado que ve el usuario (durante un scrub, el que tenía antes de empezarlo)."""
        return self.scrub_was_playing if self.scrubbing else self.playing

    def toggle_play(self) -> None:
        if self.is_playing:
            self.pause()
        else:
            self.play()

    def _finish_scrub(self) -> None:
        if self.scrubbing:
            self.pos = self.scrub_target
            self.scrubbing = False
            self._scrub_rate = 0.0

    def seek(self, seconds: float) -> None:
        if self.loaded:
            self.pos = float(np.clip(seconds * self.sr, 0, len(self.audio) - 1))
            self.ended = False

    # ------------------------------------------------------------------ CUE (estilo CDJ)
    def cue_press(self) -> None:
        if not self.loaded:
            return
        self._finish_scrub()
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
        if self.scrubbing:
            if self.hotcues[i] is None:   # crear el hot cue justo donde está el cabezal del scrub
                self.hotcues[i] = self.scrub_target / self.sr
                return "set"
            self._finish_scrub()
        if self.hotcues[i] is None:
            self.hotcues[i] = self.pos / self.sr
            return "set"
        # Saltar y QUEDAR sonando desde ese punto (también si estaba en pausa). Antes, en pausa,
        # solo sonaba mientras se mantenía el pad, y como los pads del DDJ envían «soltado» casi
        # al instante, la canción parecía no arrancar.
        self.pos = self.hotcues[i] * self.sr
        self.ended = False
        self._preview = None
        self.playing = True
        return "jump"

    def hotcue_release(self, i: int) -> None:
        """Soltar un hot cue no hace nada: la canción sigue sonando desde ese punto."""

    def hotcue_clear(self, i: int) -> None:
        if 0 <= i < N_HOTCUES:
            self.hotcues[i] = None

    # ------------------------------------------------------------------ scrubbing
    # Mientras se arrastra el waveform (o se gira el jog en pausa) el deck "persigue"
    # la posición objetivo a la velocidad del arrastre: se oye el audio hacia
    # adelante o hacia atrás, como un vinilo.
    def scrub_begin(self, source: str = "mouse") -> None:
        if not self.loaded:
            return
        if not self.scrubbing:
            self.scrub_was_playing = self.playing
            self._scrub_rate = 0.0
        self.scrub_target = self.pos
        self.scrubbing = True
        self.scrub_source = source
        self._preview = None

    def scrub_to(self, seconds: float) -> None:
        if self.scrubbing and self.loaded:
            self.scrub_target = float(np.clip(seconds * self.sr, 0, len(self.audio) - 1))
            self.scrub_touched = time.monotonic()

    def scrub_by(self, delta_s: float) -> None:
        if self.scrubbing and self.loaded:
            self.scrub_to(self.scrub_target / self.sr + delta_s)

    def scrub_end(self) -> None:
        if not self.scrubbing:
            return
        self.pos = self.scrub_target
        self.scrubbing = False
        self.ended = False
        self.playing = self.scrub_was_playing

    def scrub_idle_check(self, timeout: float = 0.18) -> None:
        """El scrub del jog termina solo cuando se deja de girar."""
        if self.scrubbing and self.scrub_source in ("jog", "wheel") and time.monotonic() - self.scrub_touched > timeout:
            self.scrub_end()

    def nudge(self, seconds: float) -> None:
        """Ajuste fino de la posición (rueda del ratón / flechas)."""
        if self.scrubbing:
            self.scrub_by(seconds)
        else:
            self.seek(self.position_s + seconds)

    # ------------------------------------------------------------------ jog
    def jog(self, delta: int, mode: str = "bend") -> None:
        """delta: ticks relativos del jog (+ adelante, - atrás)."""
        if not self.loaded:
            return
        if mode == "search":
            self.seek(self.position_s + delta * 0.25)
        elif self.playing and not self.scrubbing:
            k = 0.004 if mode == "bend" else 0.02
            self.bend = float(np.clip(self.bend + delta * k, -0.9, 0.9))
        else:
            # en pausa: scrubbing audible (se escucha mientras giras)
            if not self.scrubbing:
                self.scrub_begin("jog")
            self.scrub_by(delta * (0.0025 if mode == "scratch" else 0.006))

    # ------------------------------------------------------------------ audio
    def _read(self, audio: np.ndarray, start: float, rate: float, n: int) -> np.ndarray:
        """Lee n muestras desde ``start`` avanzando ``rate`` por muestra (puede ser negativo)."""
        out = np.zeros((n, 2), dtype=np.float32)
        length = len(audio)
        idx = start + np.arange(n) * rate
        valid = (idx >= 0) & (idx < length - 1)
        if not valid.any():
            return out
        iv = idx[valid]
        i0 = iv.astype(np.int64)
        frac = (iv - i0)[:, None].astype(np.float32)
        out[valid] = audio[i0] * (1 - frac) + audio[i0 + 1] * frac
        return out

    def render(self, n: int) -> np.ndarray:
        if self.scrubbing and self.audio is not None:
            return self._render_scrub(n)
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
                out = self._read(audio, self.pos, rate, n)
                self.pos = float(self.pos + n * rate)
            if self.pos >= length - 1:
                self.pos = float(length - 1)
                self.playing = False
                self.ended = True
                self._preview = None
        out *= self.volume
        self.peak = max(float(np.max(np.abs(out))) if out.size else 0.0, self.peak * 0.8)
        return out

    def _render_scrub(self, n: int) -> np.ndarray:
        with self._lock:
            audio = self.audio
            if audio is None:
                return np.zeros((n, 2), dtype=np.float32)
            # velocidad = distancia al objetivo, suavizada (evita "clics"), máx. 4x
            want = float(np.clip((self.scrub_target - self.pos) / n, -4.0, 4.0))
            rate = 0.55 * self._scrub_rate + 0.45 * want
            if abs(rate) < 0.02 and abs(self.scrub_target - self.pos) < n * 0.02:
                rate = 0.0
            # rampa de velocidad dentro del bloque
            ramp = np.linspace(self._scrub_rate, rate, n, dtype=np.float64)
            idx = self.pos + np.cumsum(ramp)
            self._scrub_rate = rate
            length = len(audio)
            out = np.zeros((n, 2), dtype=np.float32)
            valid = (idx >= 0) & (idx < length - 1)
            if valid.any():
                iv = idx[valid]
                i0 = iv.astype(np.int64)
                frac = (iv - i0)[:, None].astype(np.float32)
                out[valid] = audio[i0] * (1 - frac) + audio[i0 + 1] * frac
            self.pos = float(np.clip(idx[-1], 0, length - 1))
            # a velocidad muy baja el audio se atenúa (como un vinilo casi detenido)
            speed = np.abs(ramp)[:, None].astype(np.float32)
            out *= np.clip(speed * 2.5, 0.0, 1.0)
        out *= self.volume
        self.peak = max(float(np.max(np.abs(out))) if out.size else 0.0, self.peak * 0.8)
        return out
