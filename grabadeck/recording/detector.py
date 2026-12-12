"""Detector de fin de canción.

Combina varias señales porque NINGUNA sola es fiable:

1. **Silencio sostenido** (siempre activo): la energía cae por debajo del umbral
   durante ``min_silence_s`` segundos, y la canción ya dura al menos ``min_song_s``.
2. **Metadatos del sistema** (Windows SMTC: Spotify, navegadores, reproductor de
   Windows, etc.):
     * *Cambio de pista*: cuando el título cambia, la canción terminó aunque no
       haya habido silencio (listas sin pausa / gapless). El punto de corte exacto
       se busca como el mínimo de energía en una ventana alrededor del evento.
     * *Tiempo restante*: si el reproductor dice que a la canción le quedan
       varios segundos, un silencio se considera **intencional** y no se corta
       (salvo que supere ``max_intentional_silence_s``).
3. **Caída brusca de energía** (opcional, ``tight_transitions``): para listas sin
   metadatos con transiciones muy cortas. Puede dar falsos positivos.

El detector es puro (sin E/S) para poder probarlo con audio sintético.
Trabaja con "frames" de ``frame_ms`` milisegundos.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np

_EPS = 1e-12


@dataclass
class DetectorConfig:
    frame_ms: int = 50
    silence_db: float = -50.0
    min_silence_s: float = 2.0
    min_song_s: float = 30.0
    max_intentional_silence_s: float = 12.0
    use_metadata: bool = True
    tight_transitions: bool = False
    start_confirm_s: float = 0.30      # audio continuo necesario para "empezó la canción"
    preroll_s: float = 0.10            # margen antes del primer sonido
    tail_s: float = 0.30               # margen después del último sonido (colas de reverb)
    meta_search_back_s: float = 4.0    # ventana hacia atrás para buscar el corte tras un cambio de pista
    meta_lookahead_s: float = 0.6      # y hacia adelante
    meta_min_elapsed_s: float = 5.0    # ignorar cambios de pista al inicio de una canción
    intentional_margin_s: float = 3.0  # "le quedan > X s" => silencio intencional
    dip_db_below: float = 24.0         # caída relativa al volumen típico de la canción
    dip_min_s: float = 0.25


@dataclass
class SongStarted:
    start_sample: int


@dataclass
class SongEnded:
    end_sample: int
    next_start_sample: Optional[int]   # None => la siguiente empieza cuando vuelva el audio
    reason: str                        # "silencio", "metadatos", "caida", "fragmento"
    fragment: bool = False             # True => trozo demasiado corto (p. ej. cola de la canción anterior)


@dataclass
class DetectorStatus:
    state: str = "esperando"
    level_db: float = -120.0
    silence_s: float = 0.0
    song_elapsed_s: float = 0.0
    remaining_s: Optional[float] = None
    threshold_db: float = -50.0
    last_reason: str = ""


class SongEndDetector:
    WAITING, SONG, GAP = "esperando", "cancion", "pausa"

    def __init__(self, sample_rate: int, config: DetectorConfig | None = None):
        self.sr = int(sample_rate)
        self.cfg = config or DetectorConfig()
        self.hop = max(1, int(self.sr * self.cfg.frame_ms / 1000))
        self._leftover = np.zeros(0, dtype=np.float64)
        self.frame_db: list[float] = []
        self.state = self.WAITING
        self.song_start_frame = 0
        self._loud_run = 0
        self._quiet_run = 0
        self._quiet_start = 0
        self._last_loud_frame = -1
        self._noise_samples: list[float] = []
        self._threshold = self.cfg.silence_db
        self._ref_db: Optional[float] = None
        self._dip_run = 0
        self._dip_start = 0
        self._gap_floor_frame = 0          # no empezar una canción antes de este frame
        self._remaining: Optional[float] = None
        self._remaining_frame = 0
        self._pending_meta: list[int] = []  # frames de eventos de cambio de pista
        self.status = DetectorStatus(threshold_db=self.cfg.silence_db)

    # ------------------------------------------------------------------ utilidades
    def _s(self, frames: int) -> float:
        return frames * self.hop / self.sr

    def _f(self, seconds: float) -> int:
        return max(1, int(round(seconds * self.sr / self.hop)))

    @property
    def frames_processed(self) -> int:
        return len(self.frame_db)

    # ------------------------------------------------------------------ metadatos
    def notify_track_change(self, sample_index: int) -> None:
        """El reproductor del sistema informó un título distinto."""
        if not self.cfg.use_metadata:
            return
        self._pending_meta.append(max(0, sample_index // self.hop))

    def update_remaining(self, remaining_s: Optional[float], sample_index: int) -> None:
        """Tiempo restante de la pista según el reproductor (None = desconocido)."""
        if not self.cfg.use_metadata:
            return
        self._remaining = remaining_s
        self._remaining_frame = sample_index // self.hop

    def _remaining_now(self, frame: int) -> Optional[float]:
        if self._remaining is None:
            return None
        return self._remaining - self._s(frame - self._remaining_frame)

    # ------------------------------------------------------------------ proceso
    def process(self, block: np.ndarray) -> list:
        """Recibe audio (frames x canales, float) y devuelve eventos."""
        if block.ndim == 1:
            power = block.astype(np.float64) ** 2
        else:
            power = np.mean(block.astype(np.float64) ** 2, axis=1)
        data = np.concatenate([self._leftover, power]) if self._leftover.size else power
        n = data.size // self.hop
        self._leftover = data[n * self.hop:]
        events: list = []
        if n == 0:
            return events
        ms = data[: n * self.hop].reshape(n, self.hop).mean(axis=1)
        dbs = 10.0 * np.log10(ms + _EPS)
        for d in dbs:
            self.frame_db.append(float(d))
            self._step(len(self.frame_db) - 1, float(d), events)
        return events

    def _update_threshold(self) -> None:
        if len(self._noise_samples) >= self._f(1.0):
            nf = float(np.percentile(self._noise_samples[-400:], 50))
            self._threshold = float(np.clip(nf + 6.0, self.cfg.silence_db, self.cfg.silence_db + 12.0))
        self.status.threshold_db = self._threshold

    def _update_ref(self, i: int) -> None:
        if i % 20:
            return
        lo = max(self.song_start_frame, i - 400)
        win = np.asarray(self.frame_db[lo:i + 1])
        loud = win[win > self._threshold]
        if loud.size >= 20:
            self._ref_db = float(np.percentile(loud, 60))

    def _step(self, i: int, d: float, events: list) -> None:
        cfg = self.cfg
        quiet = d < self._threshold
        st = self.status
        st.level_db = d
        st.remaining_s = self._remaining_now(i)

        if self.state in (self.WAITING, self.GAP):
            if self.state == self.WAITING and not quiet:
                # Ruido de fondo constante (p. ej. entrada analógica) por encima del umbral:
                # solo cuenta como música si sobresale claramente del piso de ruido.
                self._floor_min = min(getattr(self, "_floor_min", d), d)
                if self._floor_min < cfg.silence_db + 15 and d < self._floor_min + 10:
                    quiet = True
            if quiet:
                self._loud_run = 0
                if self.state == self.WAITING and d < cfg.silence_db + 15:
                    self._noise_samples.append(d)
                    if len(self._noise_samples) % 10 == 0:
                        self._update_threshold()
            else:
                self._loud_run += 1
                self._last_loud_frame = i
            if self._loud_run >= self._f(cfg.start_confirm_s):
                start = i - self._loud_run + 1 - self._f(cfg.preroll_s)
                self._begin_song(max(start, self._gap_floor_frame, 0), events)
            # los cambios de pista durante una pausa no cortan nada
            self._pending_meta.clear()
            st.state, st.silence_s = self.state, 0.0
            st.song_elapsed_s = 0.0
            return

        # ---- estado: dentro de una canción
        if quiet:
            if self._quiet_run == 0:
                self._quiet_start = i
            self._quiet_run += 1
        else:
            self._quiet_run = 0
            self._last_loud_frame = i
        self._update_ref(i)
        elapsed = self._s(i - self.song_start_frame)
        silence = self._s(self._quiet_run)
        st.state, st.silence_s, st.song_elapsed_s = self.state, silence, elapsed

        # 1) cambio de pista informado por metadatos
        if self._pending_meta and self._resolve_meta(i, events):
            return

        # 2) silencio sostenido
        if silence >= cfg.min_silence_s:
            remaining = self._remaining_now(self._quiet_start)
            intentional = (
                cfg.use_metadata and remaining is not None
                and remaining - silence > cfg.intentional_margin_s
            )
            if elapsed - silence < cfg.min_song_s and not intentional:
                # Muy corto: suele ser la cola de una canción que ya sonaba al pulsar REC.
                self._end_song(self._quiet_start + self._f(cfg.tail_s), None, "fragmento", events,
                               fragment=True, now=i)
                return
            if not intentional or silence >= cfg.max_intentional_silence_s:
                reason = "silencio" if not intentional else "silencio largo"
                self._end_song(self._quiet_start + self._f(cfg.tail_s), None, reason, events, now=i)
                return
            st.last_reason = "silencio intencional (el reproductor indica que la canción continúa)"

        # 3) caída brusca (transiciones cortas sin metadatos)
        if cfg.tight_transitions and self._ref_db is not None:
            if d < self._ref_db - cfg.dip_db_below:
                if self._dip_run == 0:
                    self._dip_start = i
                self._dip_run += 1
            else:
                dip_ok = self._dip_run >= self._f(cfg.dip_min_s) and d > self._ref_db - 10
                if dip_ok and self._s(self._dip_start - self.song_start_frame) >= cfg.min_song_s:
                    remaining = self._remaining_now(self._dip_start)
                    if remaining is None or remaining < cfg.intentional_margin_s:
                        seg = np.asarray(self.frame_db[self._dip_start:i])
                        cut = self._dip_start + int(np.argmin(seg))
                        self._dip_run = 0
                        self._end_song(cut, cut, "caida", events, now=i)
                        return
                self._dip_run = 0

    def _resolve_meta(self, i: int, events: list) -> bool:
        cfg = self.cfg
        ev = self._pending_meta[0]
        if i < ev + self._f(cfg.meta_lookahead_s):
            return False
        self._pending_meta.pop(0)
        if self._s(ev - self.song_start_frame) < cfg.meta_min_elapsed_s:
            return False  # el título cambió justo al empezar: es la misma canción nueva
        lo = max(self.song_start_frame + self._f(2.0), ev - self._f(cfg.meta_search_back_s))
        hi = min(i + 1, ev + self._f(cfg.meta_lookahead_s) + 1)
        if hi - lo < 2:
            return False
        win = np.asarray(self.frame_db[lo:hi])
        cut = lo + int(np.argmin(win))
        if win[cut - lo] < self._threshold:
            # Hay un hueco de silencio: terminar donde empezó el silencio.
            k = cut
            while k > lo and self.frame_db[k - 1] < self._threshold:
                k -= 1
            j = cut
            while j < i and self.frame_db[j] < self._threshold:
                j += 1
            end = min(k + self._f(cfg.tail_s), j)
            if j >= i:   # el silencio sigue: esperar a que vuelva el audio
                self._end_song(end, None, "metadatos", events, now=i)
            else:
                self._end_song(end, max(end, j - self._f(cfg.preroll_s)), "metadatos", events, now=i)
        else:
            self._end_song(cut, cut, "metadatos", events, now=i)
        return True

    def _begin_song(self, start_frame: int, events: list) -> None:
        self.state = self.SONG
        self.song_start_frame = start_frame
        self._quiet_run = 0
        self._dip_run = 0
        self._ref_db = None
        events.append(SongStarted(start_frame * self.hop))

    def _end_song(self, end_frame: int, next_start_frame: Optional[int], reason: str,
                  events: list, fragment: bool = False, now: int = 0) -> None:
        end_frame = max(self.song_start_frame + 1, min(end_frame, now + 1))
        self.status.last_reason = reason
        if next_start_frame is None:
            events.append(SongEnded(end_frame * self.hop, None, reason, fragment))
            self.state = self.GAP
            self._loud_run = 0
            self._gap_floor_frame = end_frame
            # si después del corte ya hay audio (p. ej. el silencio terminó), contarlo
            for k in range(end_frame, now + 1):
                if self.frame_db[k] >= self._threshold:
                    self._loud_run += 1
                else:
                    self._loud_run = 0
        else:
            events.append(SongEnded(end_frame * self.hop, next_start_frame * self.hop, reason, fragment))
            self._begin_song(next_start_frame, events)
            self._pending_meta.clear()

    # ------------------------------------------------------------------ parada manual
    def manual_end_sample(self, total_samples: int, trim: bool = True) -> int:
        """Dónde terminar la canción si el usuario pulsa DETENER."""
        if not trim or self._last_loud_frame < 0:
            return total_samples
        end = (self._last_loud_frame + 1 + self._f(self.cfg.tail_s)) * self.hop
        return int(min(end, total_samples))
