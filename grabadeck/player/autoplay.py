"""Reproducción continua de playlists (cola por deck).

Modos (se guardan en la configuración, sección "playlists"):
  * continue       : al terminar una canción, cargar y reproducir la siguiente.
  * repeat         : al terminar la lista, volver a empezarla (bucle).
  * next_playlist  : al terminar la lista, seguir con la siguiente playlist.
  * shuffle        : orden aleatorio (sin repetir hasta agotar la lista).

``repeat`` y ``next_playlist`` son excluyentes. Las pistas cuyo archivo ya no
existe se saltan automáticamente.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from ..library.store import LibraryStore


@dataclass
class QueueContext:
    playlist_id: str
    index: int
    path: str
    played: set = field(default_factory=set)   # para el modo aleatorio
    peeked: Optional[tuple[str, int]] = None   # siguiente ya calculada (para precargar)


class AutoPlay:
    def __init__(self, store: LibraryStore, modes: dict, exists: Callable[[str], bool] = None):
        self.store = store
        self.modes = modes
        self.exists = exists or (lambda p: Path(p).exists())
        self.ctx: dict[int, QueueContext] = {}

    # ------------------------------------------------------------------ modos
    def mode(self, name: str) -> bool:
        return bool(self.modes.get(name, False))

    def set_mode(self, name: str, value: bool) -> None:
        self.modes[name] = bool(value)
        if name == "repeat" and value:
            self.modes["next_playlist"] = False
        if name == "next_playlist" and value:
            self.modes["repeat"] = False
        for c in self.ctx.values():
            c.peeked = None   # la siguiente puede cambiar

    # ------------------------------------------------------------------ contexto
    def start(self, deck: int, playlist_id: str, index: int) -> Optional[str]:
        pl = self.store.get(playlist_id)
        if not pl or not (0 <= index < len(pl.tracks)):
            self.ctx.pop(deck, None)
            return None
        path = pl.tracks[index]
        self.ctx[deck] = QueueContext(playlist_id, index, path, {index})
        return path

    def clear(self, deck: int) -> None:
        self.ctx.pop(deck, None)

    def current(self, deck: int) -> Optional[QueueContext]:
        return self.ctx.get(deck)

    def _current_index(self, c: QueueContext, tracks: list[str]) -> int:
        """La lista pudo editarse mientras sonaba: ubicar la pista actual de nuevo."""
        if 0 <= c.index < len(tracks) and tracks[c.index] == c.path:
            return c.index
        if c.path in tracks:
            return tracks.index(c.path)
        return min(c.index, len(tracks)) - 1   # se borró: seguir desde donde estaba

    def _first_playable(self, tracks: list[str], start: int, step: int) -> Optional[int]:
        i = start
        while 0 <= i < len(tracks):
            if self.exists(tracks[i]):
                return i
            i += step
        return None

    def _compute_next(self, c: QueueContext, step: int = 1) -> Optional[tuple[str, int]]:
        pl = self.store.get(c.playlist_id)
        if not pl:
            return None
        tracks = pl.tracks
        if self.mode("shuffle") and step > 0:
            options = [i for i, t in enumerate(tracks) if i not in c.played and self.exists(t)]
            if options:
                return c.playlist_id, random.choice(options)
            return self._end_of_list(c, tracks)
        cur = self._current_index(c, tracks)
        i = self._first_playable(tracks, cur + step, step)
        if i is not None:
            return c.playlist_id, i
        if step < 0:
            return (c.playlist_id, cur) if 0 <= cur < len(tracks) else None
        return self._end_of_list(c, tracks)

    def _end_of_list(self, c: QueueContext, tracks: list[str]) -> Optional[tuple[str, int]]:
        if self.mode("repeat"):
            c.played = set()
            if self.mode("shuffle"):
                options = [i for i, t in enumerate(tracks) if self.exists(t)]
                return (c.playlist_id, random.choice(options)) if options else None
            i = self._first_playable(tracks, 0, 1)
            return (c.playlist_id, i) if i is not None else None
        if self.mode("next_playlist"):
            ids = [p.id for p in self.store.playlists]
            if c.playlist_id not in ids:
                return None
            for pid in ids[ids.index(c.playlist_id) + 1:]:
                pl = self.store.get(pid)
                if self.mode("shuffle"):
                    options = [i for i, t in enumerate(pl.tracks) if self.exists(t)]
                    if options:
                        return pid, random.choice(options)
                else:
                    i = self._first_playable(pl.tracks, 0, 1)
                    if i is not None:
                        return pid, i
        return None

    # ------------------------------------------------------------------ avanzar
    def peek(self, deck: int) -> Optional[str]:
        """Ruta de la siguiente canción (sin avanzar); se usa para precargarla."""
        c = self.ctx.get(deck)
        if not c:
            return None
        if c.peeked is None:
            c.peeked = self._compute_next(c, 1) or ("", -1)
        pid, i = c.peeked
        pl = self.store.get(pid) if pid else None
        return pl.tracks[i] if pl and 0 <= i < len(pl.tracks) else None

    def advance(self, deck: int, step: int = 1) -> Optional[tuple[str, str, int]]:
        """Pasa a la siguiente (step=1) o anterior (step=-1).
        Devuelve (ruta, playlist_id, índice) o None si la cola terminó."""
        c = self.ctx.get(deck)
        if not c:
            return None
        if step > 0 and c.peeked is not None:
            nxt = c.peeked if c.peeked[1] >= 0 else None
        else:
            nxt = self._compute_next(c, step)
        c.peeked = None
        if not nxt:
            return None
        pid, i = nxt
        pl = self.store.get(pid)
        if not pl or not (0 <= i < len(pl.tracks)):
            return None
        if pid != c.playlist_id:
            c.played = set()
        c.playlist_id, c.index, c.path = pid, i, pl.tracks[i]
        c.played.add(i)
        return c.path, pid, i
