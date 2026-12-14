"""Orquesta la grabación: captura -> archivo de sesión -> detector -> segmentos.

Toda la sesión se escribe en un archivo crudo float32 (sin pérdida). Cada
canción detectada es un *segmento* (inicio/fin en muestras) dentro de ese
archivo; exportar solo lee ese rango. Así, cortar no requiere tener nada en
memoria y no se pierde calidad.
"""
from __future__ import annotations

import itertools
import json
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import QObject, Signal

from ..paths import sessions_dir
from . import media_session
from .capture import CaptureBackend
from .detector import DetectorConfig, SongEndDetector, SongEnded, SongStarted

_ids = itertools.count(1)


@dataclass
class Session:
    raw_path: Path
    sample_rate: int
    channels: int

    def read(self, start: int, end: int) -> np.ndarray:
        mm = np.memmap(self.raw_path, dtype=np.float32, mode="r")
        total = mm.size // self.channels
        start, end = max(0, start), min(end, total)
        out = np.array(mm[start * self.channels:end * self.channels]).reshape(-1, self.channels)
        del mm
        return out

    @property
    def meta_path(self) -> Path:
        return self.raw_path.with_suffix(".json")

    def total_frames(self) -> int:
        try:
            return self.raw_path.stat().st_size // (4 * self.channels)
        except OSError:
            return 0

    def write_meta(self, segments: list, recording: bool = False) -> None:
        """Anota en disco las canciones de esta sesión (para recuperarlas si el programa
        se cierra de golpe). Escritura atómica: nunca queda un archivo a medias."""
        data = {"sample_rate": self.sample_rate, "channels": self.channels, "recording": recording,
                "segments": [{"start": g.start, "end": g.end, "title": g.title, "artist": g.artist,
                              "reason": g.reason, "fragment": g.fragment, "exported": list(g.exported)}
                             for g in segments if g.session is self]}
        tmp = self.meta_path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.meta_path)
        except OSError as exc:
            print("[sesión] no se pudo anotar la sesión:", exc)

    def delete(self) -> None:
        for p in (self.raw_path, self.raw_path.with_suffix(".json")):
            try:
                p.unlink()
            except OSError:
                pass


@dataclass
class Segment:
    session: Session
    start: int
    end: int = -1
    title: str = ""
    artist: str = ""
    reason: str = ""
    fragment: bool = False
    id: int = field(default_factory=lambda: next(_ids))
    exported: list = field(default_factory=list)

    @property
    def duration_s(self) -> float:
        return max(0, self.end - self.start) / self.session.sample_rate

    def display_name(self) -> str:
        if self.title:
            return f"{self.artist} - {self.title}" if self.artist else self.title
        return f"Grabación {self.id:02d}"

    def read(self) -> np.ndarray:
        return self.session.read(self.start, self.end)


class Recorder(QObject):
    levels = Signal(float, float)                 # dBFS pico L / R (después de la ganancia)
    clipped = Signal(int)                         # muestras saturadas (>= 0 dBFS) en el último intervalo
    status = Signal(dict)                         # estado del detector y metadatos
    segment_finished = Signal(object)             # Segment
    stopped = Signal(str)                         # motivo ("manual", "auto", "error: ...")
    started = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.backend: Optional[CaptureBackend] = None
        self.detector: Optional[SongEndDetector] = None
        self.session: Optional[Session] = None
        self.sessions: list[Session] = []
        self.current: Optional[Segment] = None
        self.total = 0
        self.chain = False
        self.trim = True
        self._thread: Optional[threading.Thread] = None
        self._stop_evt = threading.Event()
        self._stop_reason = "manual"
        self._meta_q: "queue.Queue" = queue.Queue()
        self._monitor: Optional[media_session.MediaSessionMonitor] = None
        self._meta = media_session.MediaInfo()
        self._last_key = None
        self.recording = False
        self.gain_db = 0.0             # ganancia de grabación (se puede mover en vivo)
        self._gain_applied = 1.0
        self.monitoring = False
        self._mon_thread: Optional[threading.Thread] = None
        self._mon_stop = threading.Event()
        self._mon_backend: Optional[CaptureBackend] = None
        self._closed_in_session = 0

    # ------------------------------------------------------------------ API
    def start(self, backend: CaptureBackend, cfg: DetectorConfig, chain: bool, trim: bool) -> None:
        if self.recording:
            return
        self.backend = backend
        self.chain, self.trim = chain, trim
        self._gain_applied = float(10 ** (self.gain_db / 20.0))
        self.detector = SongEndDetector(backend.sample_rate, cfg)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        raw = sessions_dir() / f"sesion-{stamp}.f32"
        self.session = Session(raw, backend.sample_rate, backend.channels)
        self.session.write_meta([], recording=True)
        self.sessions.append(self.session)
        self.current = None
        self.total = 0
        self._closed_in_session = 0
        self._last_key = None
        self._stop_evt.clear()
        self._stop_reason = "manual"
        while not self._meta_q.empty():
            self._meta_q.get_nowait()
        if cfg.use_metadata:
            self._monitor = media_session.MediaSessionMonitor(lambda info: self._meta_q.put(info))
            self._monitor.start()
        backend.start()
        self.recording = True
        self._thread = threading.Thread(target=self._run, daemon=True, name="recorder")
        self._thread.start()
        self.started.emit()

    def stop(self, reason: str = "manual") -> None:
        if not self.recording:
            return
        self._stop_reason = reason
        self._stop_evt.set()

    def _apply_gain(self, block: np.ndarray) -> np.ndarray:
        """Aplica la ganancia en float 32 (sin pérdida). Si cambió, hace una rampa suave
        dentro del bloque para que no se oiga un "clic"."""
        target = float(10 ** (self.gain_db / 20.0))
        start = self._gain_applied
        self._gain_applied = target
        if abs(target - 1.0) < 1e-9 and abs(start - 1.0) < 1e-9:
            return block
        if abs(target - start) < 1e-9:
            return block * np.float32(target)
        ramp = np.linspace(start, target, len(block), dtype=np.float32)[:, None]
        return block * ramp

    # ------------------------------------------------------------------ monitoreo (sin grabar)
    def start_monitor(self, backend: CaptureBackend) -> None:
        """Muestra el nivel (con la ganancia) sin grabar, para ajustarla antes de empezar."""
        if self.recording or self.monitoring:
            return
        self._mon_backend = backend
        self._mon_stop.clear()
        backend.start()
        self.monitoring = True
        self._gain_applied = float(10 ** (self.gain_db / 20.0))
        self._mon_thread = threading.Thread(target=self._monitor_run, daemon=True, name="monitor")
        self._mon_thread.start()

    def stop_monitor(self) -> None:
        if not self.monitoring:
            return
        self._mon_stop.set()
        if self._mon_thread:
            self._mon_thread.join(timeout=2)
        self.monitoring = False

    def _monitor_run(self) -> None:
        backend = self._mon_backend
        peak = np.zeros(backend.channels)
        last = 0.0
        try:
            while not self._mon_stop.is_set():
                try:
                    block = backend.queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                block = self._apply_gain(np.ascontiguousarray(block, dtype=np.float32))
                if block.size:
                    peak = np.maximum(peak, np.max(np.abs(block), axis=0))
                    clip = int(np.count_nonzero(np.abs(block) >= 0.999))
                    if clip:
                        self.clipped.emit(clip)
                now = time.monotonic()
                if now - last > 0.05:
                    last = now
                    db = 20 * np.log10(peak + 1e-9)
                    self.levels.emit(float(db[0]), float(db[min(1, len(db) - 1)]))
                    peak[:] = 0
        finally:
            backend.stop()

    def metadata_available(self) -> bool:
        return media_session.available()

    # ------------------------------------------------------------------ hilo
    def _run(self) -> None:
        fh = open(self.session.raw_path, "wb")
        last_ui = 0.0
        peak = np.zeros(self.backend.channels)
        try:
            last_block = time.monotonic()
            while not self._stop_evt.is_set():
                self._drain_meta()
                try:
                    block = self.backend.queue.get(timeout=0.1)
                except queue.Empty:
                    # con keep-alive el audio nunca deja de llegar: si deja de llegar, el
                    # dispositivo se desconectó (p. ej. se desenchufó el controlador)
                    if self.backend.has_keepalive and time.monotonic() - last_block > 3.0:
                        self._stop_reason = ("error: el dispositivo de audio dejó de responder "
                                             "(¿se desconectó?). Lo grabado hasta ahora se conservó.")
                        break
                    continue
                last_block = time.monotonic()
                block = np.ascontiguousarray(block, dtype=np.float32)
                # el detector analiza la señal original: mover la ganancia no cambia cuándo corta
                events = self.detector.process(block)
                block = self._apply_gain(block)
                fh.write(block.tobytes())
                if block.size:
                    peak = np.maximum(peak, np.max(np.abs(block), axis=0))
                    clip = int(np.count_nonzero(np.abs(block) >= 0.999))
                    if clip:
                        self.clipped.emit(clip)
                self.total += len(block)
                for ev in events:
                    self._handle(ev)
                    if self._stop_evt.is_set():
                        break
                now = time.monotonic()
                if now - last_ui > 0.05:
                    fh.flush()
                    last_ui = now
                    db = 20 * np.log10(peak + 1e-9)
                    self.levels.emit(float(db[0]), float(db[min(1, len(db) - 1)]))
                    peak[:] = 0
                    self._emit_status()
        except Exception as exc:  # pragma: no cover
            self._stop_reason = f"error: {exc}"
        finally:
            # vaciar lo que quede en la cola
            try:
                while True:
                    block = self.backend.queue.get_nowait()
                    fh.write(np.ascontiguousarray(block, dtype=np.float32).tobytes())
                    self.total += len(block)
            except queue.Empty:
                pass
            fh.close()
            self.backend.stop()
            if self._monitor:
                self._monitor.stop()
                self._monitor = None
            if self.current is not None:
                end = self.detector.manual_end_sample(self.total, self.trim)
                reason = "manual" if self._stop_reason == "manual" else (
                    "desconectado" if self._stop_reason.startswith("error") else self._stop_reason)
                self._close_current(end, reason)
            elif self._closed_in_session == 0 and self.total > self.session.sample_rate:
                # No se detectó ninguna canción (silencio o nivel por debajo del umbral): igual se
                # registra el intento completo para que el usuario decida si guardarlo o descartarlo.
                seg = Segment(self.session, 0, title=self._meta.title, artist=self._meta.artist)
                self.current = seg
                self._close_current(self.total, "sin_audio")
            self.recording = False
            self.stopped.emit(self._stop_reason)

    def _drain_meta(self) -> None:
        while True:
            try:
                info: media_session.MediaInfo = self._meta_q.get_nowait()
            except queue.Empty:
                return
            self._meta = info
            self.detector.update_remaining(info.remaining_s if info.title else None, self.total)
            key = info.key if info.title else None
            if key and key != self._last_key:
                if self._last_key is not None:
                    self.detector.notify_track_change(self.total)
                self._last_key = key
                # Si la canción abierta acaba de empezar, el título nuevo es el suyo.
                seg = self.current
                if seg and (self.total - seg.start) / self.session.sample_rate < 8.0:
                    seg.title, seg.artist = info.title, info.artist

    def _handle(self, ev) -> None:
        if isinstance(ev, SongStarted):
            start = ev.start_sample
            if not self.trim and self._closed_in_session == 0:
                start = 0  # sin recorte: la primera canción empieza al pulsar REC
            self.current = Segment(self.session, start, title=self._meta.title, artist=self._meta.artist)
        elif isinstance(ev, SongEnded):
            if self.current is None:
                return
            self._close_current(ev.end_sample, ev.reason, ev.fragment)
            if not ev.fragment and not self.chain:
                self._stop_reason = "auto"
                self._stop_evt.set()

    def _close_current(self, end: int, reason: str, fragment: bool = False) -> None:
        seg = self.current
        self.current = None
        if seg is None:
            return
        seg.end = min(end, self.total)
        seg.reason, seg.fragment = reason, fragment
        if seg.end - seg.start < int(0.5 * self.session.sample_rate):
            return
        self._closed_in_session += 1
        self.segment_finished.emit(seg)

    def _emit_status(self) -> None:
        st = self.detector.status
        self.status.emit({
            "state": st.state,
            "level_db": st.level_db,
            "silence_s": st.silence_s,
            "song_elapsed_s": st.song_elapsed_s,
            "remaining_s": st.remaining_s,
            "threshold_db": st.threshold_db,
            "recorded_s": self.total / self.session.sample_rate,
            "now_playing": self._meta.display(),
            "last_reason": st.last_reason,
        })

    # ------------------------------------------------------------------ limpieza
    def cleanup_sessions(self) -> None:
        for s in self.sessions:
            s.delete()
        self.sessions.clear()


def find_recoverable_sessions(skip: set) -> list[tuple[Session, list[dict]]]:
    """Sesiones que quedaron en disco con grabaciones sin guardar (cierre inesperado).
    Devuelve (sesión, segmentos por recuperar)."""
    found = []
    for meta in sorted(sessions_dir().glob("sesion-*.json")):
        raw = meta.with_suffix(".f32")
        if raw in skip or not raw.exists():
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
            session = Session(raw, int(data["sample_rate"]), int(data["channels"]))
        except (OSError, ValueError, KeyError):
            continue
        segs = [g for g in data.get("segments", []) if not g.get("exported") and g["end"] > g["start"]]
        total = session.total_frames()
        last_end = max([g["end"] for g in data.get("segments", [])] or [0])
        # lo grabado después de la última canción cerrada (el programa se cerró grabando)
        if total - last_end > session.sample_rate * 2:
            segs.append({"start": last_end, "end": total, "title": "", "artist": "",
                         "reason": "recuperada", "fragment": False, "exported": []})
        if segs:
            found.append((session, segs))
        else:
            session.delete()          # todo estaba guardado: limpiar
    return found
