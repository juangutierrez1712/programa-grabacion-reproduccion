"""Lectura rápida de metadatos (título, artista, duración) con mutagen."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..player.decoder import is_audio


@dataclass
class TrackInfo:
    path: str
    title: str
    artist: str
    duration_s: float


@lru_cache(maxsize=20000)
def _read(path: str, mtime: float) -> TrackInfo:
    title, artist, dur = Path(path).stem, "", 0.0
    try:
        from mutagen import File as MFile
        f = MFile(path, easy=True)
        if f is not None:
            if getattr(f, "info", None) is not None:
                dur = float(getattr(f.info, "length", 0.0) or 0.0)
            tags = f.tags or {}
            t = tags.get("title")
            a = tags.get("artist")
            if t:
                title = str(t[0])
            if a:
                artist = str(a[0])
    except Exception:
        pass
    return TrackInfo(path, title, artist, dur)


def track_info(path: str) -> TrackInfo:
    try:
        mtime = Path(path).stat().st_mtime
    except OSError:
        return TrackInfo(path, Path(path).stem + " (no encontrado)", "", 0.0)
    return _read(str(path), mtime)


def list_folder(folder: str, recursive: bool = False) -> list[str]:
    root = Path(folder)
    if not root.is_dir():
        return []
    it = root.rglob("*") if recursive else root.iterdir()
    files = []
    try:
        for p in it:
            if p.is_file() and is_audio(p):
                files.append(str(p))
    except OSError:
        pass
    return sorted(files, key=lambda s: s.lower())


def fmt_time(seconds: float) -> str:
    if seconds is None or seconds < 0:
        return "--:--"
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
