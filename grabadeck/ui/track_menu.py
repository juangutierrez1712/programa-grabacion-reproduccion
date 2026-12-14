"""Menú "⋮" de una canción (al estilo Spotify), compartido por Reproducción y Playlists."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QInputDialog, QMenu, QWidget

from ..library.store import MIX_ID, LibraryStore

MORE = "⋮"   # ⋮


def show_in_folder(path: str) -> None:
    if not path:
        return
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(Path(path))])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))


def new_playlist_with(parent: QWidget, store: LibraryStore, paths: list[str],
                      status: Callable[[str], None]) -> None:
    name, ok = QInputDialog.getText(parent, "Nueva playlist", "Nombre de la playlist:")
    if ok and name.strip():
        pl = store.create(name)
        n = store.add_tracks(pl.id, paths)
        status(f"Playlist «{pl.name}» creada con {n} canción(es).")


def build_track_menu(parent: QWidget, store: LibraryStore, paths: list[str], *,
                     status: Callable[[str], None],
                     load: Optional[Callable[[int], None]] = None,
                     current_playlist: Optional[str] = None,
                     remove_from_current: Optional[Callable[[], None]] = None,
                     play_from_here: Optional[Callable[[], None]] = None) -> QMenu:
    menu = QMenu(parent)
    single = len(paths) == 1
    title = Path(paths[0]).stem if single else f"{len(paths)} canciones"
    head = menu.addAction(title)
    head.setEnabled(False)
    menu.addSeparator()

    if play_from_here:
        menu.addAction("▶  Reproducir desde aquí", play_from_here)
    if load:
        menu.addAction("Cargar en deck A", lambda: load(0))
        menu.addAction("Cargar en deck B", lambda: load(1))
        menu.addSeparator()

    # --- Mix (lista temporal de la pestaña Playlists)
    if current_playlist != MIX_ID:
        menu.addAction("➕  Añadir al Mix", lambda: status(
            f"{store.insert_tracks(MIX_ID, paths)} canción(es) añadida(s) al Mix."))

    # --- añadir a playlist
    add = menu.addMenu("＋  Añadir a playlist")
    for pl in store.playlists:
        already = all(p in pl.tracks for p in paths)
        label = f"{pl.name}" + ("   ✔ ya está" if already else "")
        act = add.addAction(label, lambda *_, pid=pl.id, name=pl.name: status(
            f"{store.add_tracks(pid, paths)} canción(es) añadida(s) a «{name}»."))
        act.setEnabled(not already)
    if store.playlists:
        add.addSeparator()
    add.addAction("Nueva playlist…", lambda: new_playlist_with(parent, store, paths, status))

    # --- quitar
    if current_playlist and remove_from_current:
        pl = store.get(current_playlist)
        menu.addAction(f"−  Quitar de «{pl.name if pl else 'esta playlist'}»", remove_from_current)
    containing = [pl for pl in store.playlists
                  if pl.id != current_playlist and any(p in pl.tracks for p in paths)]
    if containing:
        rm = menu.addMenu("−  Quitar de otra playlist")
        for pl in containing:
            rm.addAction(pl.name, lambda *_, pid=pl.id, name=pl.name: (
                [store.remove_path(pid, p) for p in paths], status(f"Quitada(s) de «{name}».")))

    menu.addSeparator()
    if single:
        menu.addAction("\U0001F4C2  Mostrar en la carpeta", lambda: show_in_folder(paths[0]))
        inside = store.playlists_containing(paths[0])
        info = menu.addAction("Está en: " + (", ".join(p.name for p in inside) if inside else "ninguna playlist"))
        info.setEnabled(False)
    return menu
