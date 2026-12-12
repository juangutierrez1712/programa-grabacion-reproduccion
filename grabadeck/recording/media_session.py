"""Lectura de "lo que está sonando" desde Windows (System Media Transport Controls).

Spotify, Chrome/Edge (YouTube, SoundCloud...), el reproductor multimedia de
Windows, Tidal, Deezer, etc. publican aquí el título, artista y la línea de tiempo.
Es la señal más fiable para saber que una canción terminó en listas sin pausas.

Requiere los paquetes ``winrt-Windows.Media.Control`` (pywinrt). Si no están
disponibles (o no estamos en Windows) el monitor simplemente no envía datos y
el detector trabaja solo con el audio.
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

_Manager = None
_PlaybackStatus = None
try:  # pywinrt modular (recomendado)
    from winrt.windows.media.control import (  # type: ignore
        GlobalSystemMediaTransportControlsSessionManager as _Manager,
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as _PlaybackStatus,
    )
except Exception:  # pragma: no cover - depende de la plataforma
    try:  # paquete antiguo "winsdk"
        from winsdk.windows.media.control import (  # type: ignore
            GlobalSystemMediaTransportControlsSessionManager as _Manager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as _PlaybackStatus,
        )
    except Exception:
        _Manager = None


def available() -> bool:
    return _Manager is not None and sys.platform == "win32"


@dataclass
class MediaInfo:
    title: str = ""
    artist: str = ""
    app: str = ""
    playing: bool = False
    position_s: Optional[float] = None
    duration_s: Optional[float] = None

    @property
    def key(self) -> str:
        return f"{self.artist}—{self.title}".strip()

    @property
    def remaining_s(self) -> Optional[float]:
        if self.position_s is None or not self.duration_s:
            return None
        return max(0.0, self.duration_s - self.position_s)

    def display(self) -> str:
        if not self.title:
            return ""
        return f"{self.artist} - {self.title}" if self.artist else self.title


def _seconds(value) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, _dt.timedelta):
        return value.total_seconds()
    duration = getattr(value, "duration", None)  # TimeSpan antiguo: unidades de 100 ns
    if duration is not None:
        return duration / 1e7
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class MediaSessionMonitor:
    """Hilo que consulta la sesión multimedia actual cada ``interval`` segundos.

    ``on_update(info)`` se llama en cada consulta (desde el hilo del monitor).
    """

    def __init__(self, on_update: Callable[[MediaInfo], None], interval: float = 0.25):
        self.on_update = on_update
        self.interval = interval
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last = MediaInfo()

    def start(self) -> bool:
        if not available():
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="media-session", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(self._poll())
        except Exception as exc:  # pragma: no cover
            print("[media-session] detenido:", exc)
        finally:
            loop.close()

    async def _poll(self) -> None:
        manager = await _Manager.request_async()
        while not self._stop.is_set():
            info = MediaInfo()
            try:
                session = manager.get_current_session()
                if session is not None:
                    info.app = session.source_app_user_model_id or ""
                    props = await session.try_get_media_properties_async()
                    info.title = (props.title or "").strip()
                    info.artist = (props.artist or "").strip()
                    pb = session.get_playback_info()
                    info.playing = pb is not None and pb.playback_status == _PlaybackStatus.PLAYING
                    tl = session.get_timeline_properties()
                    if tl is not None:
                        pos = _seconds(tl.position)
                        end = _seconds(tl.end_time)
                        start = _seconds(tl.start_time) or 0.0
                        if pos is not None and end and end > start:
                            # Extrapolar: muchos reproductores solo actualizan la posición cada pocos segundos.
                            last = getattr(tl, "last_updated_time", None)
                            if info.playing and isinstance(last, _dt.datetime):
                                now = _dt.datetime.now(tz=last.tzinfo) if last.tzinfo else _dt.datetime.now()
                                age = (now - last).total_seconds()
                                if 0 <= age < 600:
                                    pos += age
                            info.position_s = min(pos - start, end - start)
                            info.duration_s = end - start
            except Exception:
                pass
            self.last = info
            try:
                self.on_update(info)
            except Exception as exc:  # pragma: no cover
                print("[media-session] error en callback:", exc)
            time.sleep(self.interval)
