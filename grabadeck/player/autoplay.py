"""Reproducción continua de playlists y del Mix (cola por deck).

Comportamiento por defecto (ningún bucle activado): la lista suena en orden, de
arriba hacia abajo, y al terminar la última canción se DETIENE.

Modos, independientes para el panel central (grupo "playlist") y el Mix (grupo "mix"),
excluyentes entre sí:
  * repeat_one : bucle canción — la canción que suena se repite.
  * repeat     : bucle lista   — al terminar la última canción vuelve a la primera.
  * system     : bucle sistema — al terminar la lista sigue con la primera canción de la
                 siguiente playlist; tras la última playlist vuelve a la primera.
                 (Solo playlists: el Mix es una única lista.)

Las canciones cuyo archivo ya no existe se saltan.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from ..library.store import MIX_ID, LibraryStore

MODES = ("repeat_one", "repeat", "system")
GROUP_MODES = {"playlist": MODES, "mix": ("repeat_one", "repeat")}


def group_of(playlist_id: str) -> str:
    return "mix" if playlist_id == MIX_ID else "playlist"


@dataclass
class QueueContext:
    playlist_id: str
    index: int
    path: str
    peeked: Optional[tuple[str, int]] = None   # siguiente ya calculada (para precargar)


class AutoPlay:
    def __init__(self, store: LibraryStore, settings_section: dict, exists: Callable[[str], bool] = None):
        self.store = store
        self.cfg = settings_section
        for g in GROUP_MODES:
            modes = self.cfg.setdefault(g, {})
            if not isinstance(modes, dict):
                modes = self.cfg[g] = {}
            for m in GROUP_MODES[g]:
                modes.setdefault(m, False)
        self.exists = exists or (lambda p: Path(p).exists())
        self.ctx: dict[int, QueueContext] = {}

    # ------------------------------------------------------------------ modos
    def mode(self, name: str, group: str = "playlist") -> bool:
        return bool(self.cfg.get(group, {}).get(name, False))

    def mode_for(self, name: str, playlist_id: str) -> bool:
        return self.mode(name, group_of(playlist_id))

    def set_mode(self, group: str, name: str, value: bool) -> None:
        modes = self.cfg.setdefault(group, {})
        if value:                      # los bucles son excluyentes
            for m in GROUP_MODES[group]:
                modes[m] = False
        modes[name] = bool(value)
        for c in self.ctx.values():
            c.peeked = None            # la siguiente canción puede cambiar

    def active_mode(self, group: str) -> str:
        return next((m for m in GROUP_MODES[group] if self.mode(m, group)), "")

    # ------------------------------------------------------------------ contexto
    def start(self, deck: int, playlist_id: str, index: int) -> Optional[str]:
        pl = self.store.get(playlist_id)
        if not pl or not (0 <= index < len(pl.tracks)):
            self.ctx.pop(deck, None)
            return None
        path = pl.tracks[index]
        self.ctx[deck] = QueueContext(playlist_id, index, path)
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
        cur = self._current_index(c, tracks)
        i = self._first_playable(tracks, cur + step, step)
        if i is not None:
            return c.playlist_id, i
        if step < 0:
            return (c.playlist_id, cur) if 0 <= cur < len(tracks) else None
        return self._end_of_list(c, tracks)

    def _end_of_list(self, c: QueueContext, tracks: list[str]) -> Optional[tuple[str, int]]:
        group = group_of(c.playlist_id)
        if self.mode("repeat", group):                       # bucle lista
            i = self._first_playable(tracks, 0, 1)
            return (c.playlist_id, i) if i is not None else None
        if group == "playlist" and self.mode("system", group):  # bucle sistema
            ids = [p.id for p in self.store.playlists]
            if c.playlist_id not in ids:
                return None
            start = ids.index(c.playlist_id)
            order = ids[start + 1:] + ids[:start + 1]       # las siguientes y, al final, vuelve a empezar
            for pid in order:
                pl = self.store.get(pid)
                i = self._first_playable(pl.tracks, 0, 1)
                if i is not None:
                    return pid, i
        return None                                          # por defecto: se detiene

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
        c.playlist_id, c.index, c.path = pid, i, pl.tracks[i]
        return c.path, pid, i
