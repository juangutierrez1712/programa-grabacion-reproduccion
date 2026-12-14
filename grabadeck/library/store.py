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


MIX_ID = "__mix__"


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
        self._listeners: list = []
        # "Mix": lista temporal (solo en memoria, NO se guarda en el archivo de la biblioteca)
        self.mix = Playlist("Mix", [], MIX_ID)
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

    def subscribe(self, fn) -> None:
        """fn(kind) se llama tras cada cambio: kind = "playlists" o "cues"."""
        self._listeners.append(fn)

    def save(self, kind: str = "playlists") -> None:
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
        for fn in list(self._listeners):
            try:
                fn(kind)
            except Exception as exc:
                print("[biblioteca] aviso de cambio falló:", exc)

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
        for pl in self.playlists + [self.mix]:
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
        if playlist_id == MIX_ID:
            return self.mix
        return next((p for p in self.playlists if p.id == playlist_id), None)

    def insert_tracks(self, playlist_id: str, paths: list[str], index: Optional[int] = None,
                      allow_duplicates: bool = True) -> int:
        """Inserta en una posición (para soltar canciones en un punto concreto)."""
        pl = self.get(playlist_id)
        if not pl:
            return 0
        new = [str(Path(p)) for p in paths if allow_duplicates or str(Path(p)) not in pl.tracks]
        i = len(pl.tracks) if index is None else max(0, min(index, len(pl.tracks)))
        pl.tracks[i:i] = new
        self.save()
        return len(new)

    def move_rows(self, playlist_id: str, rows: list[int], dest: int) -> int:
        """Mueve varias filas juntas antes de ``dest`` (arrastrar para reordenar).
        Devuelve la nueva posición de la primera fila movida."""
        pl = self.get(playlist_id)
        if not pl or not rows:
            return dest
        rows = sorted(r for r in set(rows) if 0 <= r < len(pl.tracks))
        moving = [pl.tracks[r] for r in rows]
        dest -= sum(1 for r in rows if r < dest)
        for r in reversed(rows):
            pl.tracks.pop(r)
        dest = max(0, min(dest, len(pl.tracks)))
        pl.tracks[dest:dest] = moving
        self.save()
        return dest

    def clear_tracks(self, playlist_id: str) -> None:
        pl = self.get(playlist_id)
        if pl:
            pl.tracks.clear()
            self.save()

    def mix_to_playlist(self, name: str) -> Playlist:
        pl = Playlist(name.strip() or "Mix guardado", list(self.mix.tracks))
        self.playlists.append(pl)
        self.save()
        return pl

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
    def duplicate(self, playlist_id: str) -> Optional[Playlist]:
        pl = self.get(playlist_id)
        if not pl:
            return None
        copy = Playlist(f"{pl.name} (copia)", list(pl.tracks))
        self.playlists.insert(self.playlists.index(pl) + 1, copy)
        self.save()
        return copy

    def move_playlist_to(self, playlist_id: str, index: int) -> None:
        """Coloca la playlist antes de la posición ``index`` (arrastrar y soltar)."""
        pl = self.get(playlist_id)
        if not pl or pl is self.mix:
            return
        i = self.playlists.index(pl)
        if index > i:
            index -= 1
        index = max(0, min(index, len(self.playlists) - 1))
        if index != i:
            self.playlists.insert(index, self.playlists.pop(i))
            self.save()

    def move_playlist(self, playlist_id: str, step: int) -> None:
        pl = self.get(playlist_id)
        if not pl:
            return
        i = self.playlists.index(pl)
        j = max(0, min(len(self.playlists) - 1, i + step))
        if i != j:
            self.playlists.insert(j, self.playlists.pop(i))
            self.save()

    def remove_duplicates(self, playlist_id: str) -> int:
        pl = self.get(playlist_id)
        if not pl:
            return 0
        seen, keep = set(), []
        for t in pl.tracks:
            k = str(Path(t)).lower()
            if k not in seen:
                seen.add(k)
                keep.append(t)
        n = len(pl.tracks) - len(keep)
        pl.tracks = keep
        self.save()
        return n

    def sort(self, playlist_id: str, key: str) -> None:
        """key: titulo, artista, duracion, archivo, aleatorio, invertir."""
        import random
        from .scanner import track_info
        pl = self.get(playlist_id)
        if not pl:
            return
        if key == "aleatorio":
            random.shuffle(pl.tracks)
        elif key == "invertir":
            pl.tracks.reverse()
        else:
            def k(t):
                info = track_info(t)
                return {"titulo": info.title.lower(), "artista": (info.artist.lower(), info.title.lower()),
                        "duracion": info.duration_s, "archivo": Path(t).name.lower()}[key]
            pl.tracks.sort(key=k)
        self.save()

    def remove_path(self, playlist_id: str, path: str) -> bool:
        """Quita la primera aparición de ``path`` en la lista."""
        pl = self.get(playlist_id)
        if pl and path in pl.tracks:
            pl.tracks.remove(path)
            self.save()
            return True
        return False

    def playlists_containing(self, path: str) -> list[Playlist]:
        return [p for p in self.playlists if path in p.tracks]

    def total_duration(self, playlist_id: str) -> float:
        from .scanner import track_info
        pl = self.get(playlist_id)
        return sum(track_info(t).duration_s for t in pl.tracks) if pl else 0.0

    def hotcue_count(self, path: str) -> int:
        entry = self.cues.get(str(Path(path)))
        return 0 if not entry else sum(1 for h in entry.get("hotcues", []) if h is not None)

    def cues_for(self, path: str) -> tuple[float, list]:
        entry = self.cues.get(str(Path(path)), {})
        return float(entry.get("cue", 0.0)), list(entry.get("hotcues", [None] * 16))

    def save_cues(self, path: str, cue_s: float, hotcues: list) -> None:
        self.cues[str(Path(path))] = {"cue": round(cue_s, 4),
                                      "hotcues": [None if h is None else round(h, 4) for h in hotcues]}
        self.save("cues")
