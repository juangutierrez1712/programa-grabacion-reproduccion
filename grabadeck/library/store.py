"""Biblioteca del usuario: listas de reproducción y puntos CUE/HOT CUE por pista."""
from __future__ import annotations

import json
import os
import shutil
import time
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
    """Biblioteca guardada automáticamente en %APPDATA%\\GrabaDeck\\library.json.

    Igual que Serato o rekordbox, NO copia la música: guarda la *ruta* de cada
    archivo, el orden de las listas y los puntos CUE/HOT CUE. Si un archivo se
    mueve o se borra, la pista aparece como "no encontrada" y se puede reubicar.
    Al abrir la app se hace una copia de seguridad automática (se guardan 20).
    """

    BACKUPS_KEPT = 20

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path or (data_dir() / "library.json"))
        self.playlists: list[Playlist] = []
        self.cues: dict[str, dict] = {}
        self.on_saved = None          # callback opcional (la UI muestra "Guardado")
        self.load()
        self.auto_backup()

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
        if self.on_saved:
            try:
                self.on_saved()
            except Exception:
                pass

    # ------------------------------------------------------------------ copias de seguridad
    @property
    def backup_dir(self) -> Path:
        d = self.path.parent / "backups"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def auto_backup(self) -> None:
        if not self.path.exists():
            return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        try:
            shutil.copy2(self.path, self.backup_dir / f"library-{stamp}.json")
            olds = sorted(self.backup_dir.glob("library-*.json"))
            for old in olds[:-self.BACKUPS_KEPT]:
                old.unlink()
        except OSError:
            pass

    def export_backup(self, dest: str | Path) -> None:
        self.save()
        shutil.copy2(self.path, dest)

    def import_backup(self, src: str | Path) -> None:
        raw = json.loads(Path(src).read_text(encoding="utf-8"))   # valida que sea JSON
        if not isinstance(raw, dict) or "playlists" not in raw:
            raise ValueError("El archivo no es una copia de seguridad de GrabaDeck.")
        self.auto_backup()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
        self.load()
        self.save()

    # ------------------------------------------------------------------ archivos perdidos
    def all_paths(self) -> set[str]:
        paths = {t for p in self.playlists for t in p.tracks}
        paths.update(self.cues.keys())
        return paths

    def missing_paths(self) -> list[str]:
        return sorted(p for p in self.all_paths() if not Path(p).exists())

    def relocate(self, folder: str | Path, progress=None) -> tuple[int, int]:
        """Busca en ``folder`` (y subcarpetas) los archivos perdidos por nombre.
        Devuelve (reubicados, todavía perdidos)."""
        from ..player.decoder import is_audio
        missing = self.missing_paths()
        if not missing:
            return 0, 0
        index: dict[str, list[str]] = {}
        for k, (root, _dirs, files) in enumerate(os.walk(folder)):
            for f in files:
                if is_audio(f):
                    index.setdefault(f.lower(), []).append(os.path.join(root, f))
            if progress and k % 50 == 0:
                progress()
        mapping: dict[str, str] = {}
        for old in missing:
            cands = index.get(Path(old).name.lower(), [])
            if not cands:
                continue
            parent = Path(old).parent.name.lower()
            same_parent = [c for c in cands if Path(c).parent.name.lower() == parent]
            mapping[old] = (same_parent or cands)[0]
        self.apply_relocation(mapping)
        return len(mapping), len(missing) - len(mapping)

    def apply_relocation(self, mapping: dict[str, str]) -> None:
        if not mapping:
            return
        for pl in self.playlists:
            pl.tracks = [mapping.get(t, t) for t in pl.tracks]
        for old, new in mapping.items():
            if old in self.cues and new not in self.cues:
                self.cues[new] = self.cues.pop(old)
        self.save()

    def remove_missing(self) -> int:
        n = 0
        for pl in self.playlists:
            keep = [t for t in pl.tracks if Path(t).exists()]
            n += len(pl.tracks) - len(keep)
            pl.tracks = keep
        self.save()
        return n

    # ------------------------------------------------------------------ M3U (formato estándar)
    def export_m3u(self, playlist_id: str, dest: str | Path) -> int:
        pl = self.get(playlist_id)
        if not pl:
            return 0
        from .scanner import track_info
        lines = ["#EXTM3U"]
        for t in pl.tracks:
            info = track_info(t)
            name = f"{info.artist} - {info.title}" if info.artist else info.title
            lines += [f"#EXTINF:{int(info.duration_s)},{name}", t]
        Path(dest).write_text("\n".join(lines) + "\n", encoding="utf-8")
        return len(pl.tracks)

    def import_m3u(self, src: str | Path) -> Playlist:
        src = Path(src)
        text = src.read_bytes().decode("utf-8-sig", errors="replace")
        tracks = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            p = Path(line)
            if not p.is_absolute():
                p = (src.parent / p).resolve()
            tracks.append(str(p))
        pl = Playlist(src.stem, tracks)
        self.playlists.append(pl)
        self.save()
        return pl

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
    def hotcue_count(self, path: str) -> int:
        entry = self.cues.get(str(Path(path)))
        return 0 if not entry else sum(1 for h in entry.get("hotcues", []) if h is not None)

    def cues_for(self, path: str) -> tuple[float, list]:
        entry = self.cues.get(str(Path(path)), {})
        return float(entry.get("cue", 0.0)), list(entry.get("hotcues", [None] * 8))

    def save_cues(self, path: str, cue_s: float, hotcues: list) -> None:
        self.cues[str(Path(path))] = {"cue": round(cue_s, 4),
                                      "hotcues": [None if h is None else round(h, 4) for h in hotcues]}
        self.save()
