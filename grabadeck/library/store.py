"""Biblioteca del usuario: listas de reproducción y puntos CUE/HOT CUE por pista."""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..paths import data_dir


@dataclass
class Playlist:
    name: str
    tracks: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


class LibraryStore:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path or (data_dir() / "library.json"))
        self.playlists: list[Playlist] = []
        self.cues: dict[str, dict] = {}
        self.load()

    # ------------------------------------------------------------------ persistencia
    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        self.playlists = [Playlist(p.get("name", "Lista"), list(p.get("tracks", [])), p.get("id") or uuid.uuid4().hex[:12])
                          for p in raw.get("playlists", [])]
        self.cues = dict(raw.get("cues", {}))

    def save(self) -> None:
        data = {
            "version": 1,
            "playlists": [{"id": p.id, "name": p.name, "tracks": p.tracks} for p in self.playlists],
            "cues": self.cues,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    # ------------------------------------------------------------------ listas
    def get(self, playlist_id: str) -> Optional[Playlist]:
        return next((p for p in self.playlists if p.id == playlist_id), None)

    def create(self, name: str) -> Playlist:
        pl = Playlist(name.strip() or "Nueva lista")
        self.playlists.append(pl)
        self.save()
        return pl

    def rename(self, playlist_id: str, name: str) -> None:
        pl = self.get(playlist_id)
        if pl and name.strip():
            pl.name = name.strip()
            self.save()

    def delete(self, playlist_id: str) -> None:
        self.playlists = [p for p in self.playlists if p.id != playlist_id]
        self.save()

    def add_tracks(self, playlist_id: str, paths: list[str], allow_duplicates: bool = False) -> int:
        pl = self.get(playlist_id)
        if not pl:
            return 0
        added = 0
        for p in paths:
            p = str(Path(p))
            if allow_duplicates or p not in pl.tracks:
                pl.tracks.append(p)
                added += 1
        self.save()
        return added

    def remove_indices(self, playlist_id: str, indices: list[int]) -> None:
        pl = self.get(playlist_id)
        if not pl:
            return
        for i in sorted(set(indices), reverse=True):
            if 0 <= i < len(pl.tracks):
                pl.tracks.pop(i)
        self.save()

    def move(self, playlist_id: str, src: int, dst: int) -> None:
        pl = self.get(playlist_id)
        if not pl or not (0 <= src < len(pl.tracks)):
            return
        item = pl.tracks.pop(src)
        dst = max(0, min(dst, len(pl.tracks)))
        pl.tracks.insert(dst, item)
        self.save()

    def set_order(self, playlist_id: str, tracks: list[str]) -> None:
        pl = self.get(playlist_id)
        if pl:
            pl.tracks = list(tracks)
            self.save()

    # ------------------------------------------------------------------ cues
    def cues_for(self, path: str) -> tuple[float, list]:
        entry = self.cues.get(str(Path(path)), {})
        return float(entry.get("cue", 0.0)), list(entry.get("hotcues", [None] * 8))

    def save_cues(self, path: str, cue_s: float, hotcues: list) -> None:
        self.cues[str(Path(path))] = {"cue": round(cue_s, 4),
                                      "hotcues": [None if h is None else round(h, 4) for h in hotcues]}
        self.save()
