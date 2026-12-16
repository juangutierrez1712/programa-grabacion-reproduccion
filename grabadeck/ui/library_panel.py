"""Explorador de archivos (a todo el alto) + tabla de pistas de la carpeta.

Las playlists se administran en la pestaña "Playlists".
La perilla BROWSE del controlador navega el panel que tiene el "foco de
navegación" (borde verde):
  * Girar: subir/bajar en el panel activo.
  * Pulsar: en una carpeta la abre/cierra y muestra sus pistas (el foco pasa a las
    pistas); desde las pistas vuelve al explorador.
  * SHIFT + pulsar: alternar entre el explorador y las pistas.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtGui import QBrush, QColor, QCursor, QDesktopServices
from PySide6.QtCore import QDir, QMimeData, QModelIndex, Qt, QTimer, QUrl, Signal
from PySide6.QtWidgets import (QComboBox, QAbstractItemView, QFileSystemModel, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMenu, QMessageBox, QPushButton, QSplitter, QTableWidget,
                               QTableWidgetItem, QTreeView, QVBoxLayout, QWidget, QFileDialog,
                               QApplication)

from ..library.scanner import fmt_time, list_folder, track_info
from ..library.store import LibraryStore
from ..player.decoder import is_audio
from .theme import set_prop
from . import file_dialogs as fd
from .track_menu import MORE, build_track_menu

PL_ROLE = Qt.UserRole + 1


class TrackTable(QTableWidget):
    files_dropped = Signal(list)

    def __init__(self):
        super().__init__(0, 6)
        self.setHorizontalHeaderLabels(["#", "Título", "Artista", "Duración", "Hot cues", ""])
        self.verticalHeader().setVisible(False)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        h = self.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.Stretch)
        h.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(5, QHeaderView.ResizeToContents)

    def selected_paths(self) -> list[str]:
        rows = sorted({i.row() for i in self.selectedIndexes()})
        return [self.item(r, 1).data(Qt.UserRole) for r in rows if self.item(r, 1)]

    def mimeData(self, items):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(p) for p in self.selected_paths()])
        return md

    def mimeTypes(self):
        return ["text/uri-list"]

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls() and ev.source() is not self:
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasUrls() and ev.source() is not self:
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original

    def dropEvent(self, ev):
        paths = []
        for u in ev.mimeData().urls():
            p = u.toLocalFile()
            if Path(p).is_dir():
                paths += list_folder(p, recursive=True)
            elif is_audio(p):
                paths.append(p)
        if paths:
            self.files_dropped.emit(paths)
        ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original


class PlaylistList(QListWidget):
    tracks_dropped = Signal(str, list)   # playlist id, rutas

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original

    def dragMoveEvent(self, ev):
        item = self.itemAt(ev.position().toPoint())
        if ev.mimeData().hasUrls() and item is not None:
            self.setCurrentItem(item)
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original
        else:
            ev.ignore()

    def dropEvent(self, ev):
        item = self.itemAt(ev.position().toPoint())
        if item is None:
            return
        paths = []
        for u in ev.mimeData().urls():
            p = u.toLocalFile()
            if Path(p).is_dir():
                paths += list_folder(p, recursive=True)
            elif is_audio(p):
                paths.append(p)
        if paths:
            self.tracks_dropped.emit(item.data(PL_ROLE), paths)
        ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original


class LibraryPanel(QWidget):
    load_requested = Signal(int, str, object)   # deck, ruta, contexto (playlist_id, fila) o None
    manage_requested = Signal()                 # abrir la pestaña Playlists
    status_message = Signal(str)

    FOCUS_TREE, FOCUS_PLAYLISTS, FOCUS_TRACKS = 0, 1, 2

    def __init__(self, store: LibraryStore, start_folder: str, parent=None):
        super().__init__(parent)
        self.store = store
        self.source: tuple[str, str] = ("folder", start_folder)
        self.focus = self.FOCUS_TREE
        self._last_source_focus = self.FOCUS_TREE
        self._all_paths: list[str] = []

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Horizontal)
        root.addWidget(split)

        # --- izquierda: explorador + listas
        left = QSplitter(Qt.Vertical)
        tree_box = QWidget()
        tl = QVBoxLayout(tree_box)
        tl.setContentsMargins(0, 0, 0, 0)
        th = QHBoxLayout()
        th.addWidget(QLabel("EXPLORADOR DE ARCHIVOS"), 1)
        self.drive_combo = QComboBox()
        self.drive_combo.setToolTip("Ir a una unidad: discos, memorias USB y discos externos conectados")
        self.drive_combo.activated.connect(self._go_to_drive)
        th.addWidget(self.drive_combo)
        tl.addLayout(th)
        self.tree = QTreeView()
        self._folder_timer = QTimer(self, singleShot=True, interval=250)
        self._folder_timer.timeout.connect(self._show_current_folder)
        self._build_fs_model()
        self.tree.setHeaderHidden(True)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragOnly)
        self.tree.setCurrentIndex(self.fs.index(start_folder))
        self.tree.scrollTo(self.fs.index(start_folder))
        self.tree.expand(self.fs.index(start_folder))
        self.tree.clicked.connect(lambda *_: self.set_focus(self.FOCUS_TREE))
        tl.addWidget(self.tree)
        left.addWidget(tree_box)

        pl_box = QWidget()
        pl = QVBoxLayout(pl_box)
        pl.setContentsMargins(0, 0, 0, 0)
        hdr = QHBoxLayout()
        hdr.addWidget(QLabel("PLAYLISTS"), 1)
        nb = QPushButton("+")
        nb.setToolTip("Nueva playlist")
        nb.setFixedWidth(34)
        nb.clicked.connect(self.new_playlist)
        hdr.addWidget(nb)
        mg = QPushButton("Administrar \u203A")
        mg.setToolTip("Abrir la pestaña Playlists (renombrar, ordenar, reproducción continua…)")
        mg.clicked.connect(self.manage_requested)
        hdr.addWidget(mg)
        pl.addLayout(hdr)
        self.playlists = PlaylistList()
        self.playlists.itemClicked.connect(lambda it: (self.open_playlist(it.data(PL_ROLE)), self.set_focus(self.FOCUS_PLAYLISTS)))
        self.playlists.itemDoubleClicked.connect(lambda it: self.manage_requested.emit())
        self.playlists.tracks_dropped.connect(self._add_to_playlist)
        pl.addWidget(self.playlists)
        # Las playlists se administran en su propia pestaña; aquí el explorador ocupa todo el alto.
        pl_box.setParent(self)
        pl_box.hide()
        split.addWidget(left)

        # --- derecha: pistas
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.source_label = QLabel("")
        self.source_label.setProperty("class", "title")
        top.addWidget(self.source_label, 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        top.addWidget(self.search)
        self.saved_label = QLabel("\u2714 Guardado automático")
        self.saved_label.setProperty("class", "muted")
        self.saved_label.setToolTip("Las listas, su orden y los HOT CUEs se guardan solos al instante.\n"
                                    "La música no se copia: se guarda la ruta de cada archivo.")
        top.addWidget(self.saved_label)
        self.lib_btn = QPushButton("Biblioteca \u25BE")
        self.lib_btn.setMenu(self._build_library_menu())
        top.addWidget(self.lib_btn)
        rl.addLayout(top)
        self.missing_bar = QWidget()
        mb = QHBoxLayout(self.missing_bar)
        mb.setContentsMargins(8, 4, 8, 4)
        self.missing_bar.setStyleSheet("background:#3a2a12; border-radius:6px;")
        self.missing_label = QLabel("")
        mb.addWidget(self.missing_label, 1)
        fix = QPushButton("Buscar archivos perdidos…")
        fix.clicked.connect(self.relocate_missing)
        mb.addWidget(fix)
        rm = QPushButton("Quitarlos de las listas")
        rm.clicked.connect(self.remove_missing)
        mb.addWidget(rm)
        self.missing_bar.hide()
        rl.addWidget(self.missing_bar)
        self.tracks = TrackTable()
        self.tracks.doubleClicked.connect(lambda idx: self._load_row(idx.row(), None))
        self.tracks.cellClicked.connect(self._cell_clicked)
        self.tracks.files_dropped.connect(self._files_dropped_on_tracks)
        self.tracks.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tracks.customContextMenuRequested.connect(self._track_menu)
        rl.addWidget(self.tracks)
        btns = QHBoxLayout()
        for text, fn in (("Cargar en A", lambda: self.load_selected(0)), ("Cargar en B", lambda: self.load_selected(1)),
                         ("Agregar a lista…", self._add_selected_menu), ("Agregar archivos…", self._add_files_dialog)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch(1)
        self.up_btn = QPushButton("▲")
        self.down_btn = QPushButton("▼")
        self.rm_btn = QPushButton("Quitar de la lista")
        self.up_btn.clicked.connect(lambda: self._move_selected(-1))
        self.down_btn.clicked.connect(lambda: self._move_selected(1))
        self.rm_btn.clicked.connect(self._remove_selected)
        for b in (self.up_btn, self.down_btn, self.rm_btn):
            btns.addWidget(b)
            b.hide()   # ordenar/quitar se hace en la pestaña Playlists
        rl.addLayout(btns)
        split.addWidget(right)
        split.setSizes([330, 800])


        self._saved_timer = QTimer(self, singleShot=True, interval=1500)
        self._saved_timer.timeout.connect(lambda: self.saved_label.setText("\u2714 Guardado automático"))
        self.store.on_saved = self._flash_saved
        self.store.subscribe(self._on_store_changed)
        self.reload_playlists()
        self._show_folder(start_folder)
        self.set_focus(self.FOCUS_TREE)
        QTimer.singleShot(500, self.check_missing)

    # ------------------------------------------------------------------ foco de navegación
    def _focus_widgets(self):
        return [self.tree, self.playlists, self.tracks]

    def set_focus(self, which: int) -> None:
        self.focus = which
        if which != self.FOCUS_TRACKS:
            self._last_source_focus = which
        for i, w in enumerate(self._focus_widgets()):
            set_prop(w, "browseFocus", "true" if i == which else "false")

    def browse_turn(self, delta: int) -> None:
        steps = int(delta)
        if self.focus == self.FOCUS_TREE:
            idx = self.tree.currentIndex()
            if not idx.isValid():
                idx = self.fs.index(0, 0, QModelIndex())
            for _ in range(abs(steps)):
                nxt = self.tree.indexBelow(idx) if steps > 0 else self.tree.indexAbove(idx)
                if not nxt.isValid():
                    break
                idx = nxt
            self.tree.setCurrentIndex(idx)
            self.tree.scrollTo(idx)
        else:
            w = self.playlists if self.focus == self.FOCUS_PLAYLISTS else self.tracks
            count = w.count() if isinstance(w, QListWidget) else w.rowCount()
            if count == 0:
                return
            row = w.currentRow()
            row = max(0, min(count - 1, (row if row >= 0 else -1 if steps > 0 else count) + steps))
            if isinstance(w, QListWidget):
                w.setCurrentRow(row)
                self.open_playlist(w.item(row).data(PL_ROLE))
            else:
                w.selectRow(row)
                w.scrollToItem(w.item(row, 1))

    def browse_press(self) -> None:
        if self.focus == self.FOCUS_TREE:
            idx = self.tree.currentIndex()
            if idx.isValid():
                self.tree.setExpanded(idx, not self.tree.isExpanded(idx))
                self._show_folder(self.fs.filePath(idx))
                if self.tracks.rowCount():
                    self.set_focus(self.FOCUS_TRACKS)
                    self.tracks.selectRow(0)
        elif self.focus == self.FOCUS_PLAYLISTS:
            it = self.playlists.currentItem()
            if it:
                self.open_playlist(it.data(PL_ROLE))
                self.set_focus(self.FOCUS_TRACKS)
                if self.tracks.rowCount():
                    self.tracks.selectRow(0)
        else:
            self.set_focus(self._last_source_focus)

    def browse_back(self) -> None:
        """SHIFT + BROWSE: alternar entre el explorador de carpetas y la lista de pistas."""
        self.set_focus(self.FOCUS_TRACKS if self.focus == self.FOCUS_TREE else self.FOCUS_TREE)
        if self.focus == self.FOCUS_TRACKS and not self._selected_rows() and self.tracks.rowCount():
            self.tracks.selectRow(0)
    def load_from_controller(self, deck: int) -> None:
        """Botón LOAD: carga la pista seleccionada; si el foco está en una carpeta
        o lista, la abre y carga su primera pista."""
        if self.focus == self.FOCUS_TRACKS:
            self.load_selected(deck)
            return
        if self.focus == self.FOCUS_TREE:
            idx = self.tree.currentIndex()
            if idx.isValid():
                self._show_folder(self.fs.filePath(idx))
        else:
            it = self.playlists.currentItem()
            if it:
                self.open_playlist(it.data(PL_ROLE))
        if self.tracks.rowCount():
            self.set_focus(self.FOCUS_TRACKS)
            self.tracks.selectRow(0)
            self._load_row(0, deck)
        else:
            self.status_message.emit("No hay pistas de audio en esa carpeta/lista.")

    # ------------------------------------------------------------------ pistas
    def _show_current_folder(self) -> None:
        idx = self.tree.currentIndex()
        if idx.isValid():
            self._show_folder(self.fs.filePath(idx))

    def _show_folder(self, folder: str) -> None:
        self.source = ("folder", folder)
        self.source_label.setText(f"\U0001F4C1 {Path(folder).name or folder}")
        self._fill(list_folder(folder))
        self.rm_btn.setEnabled(False)
        self.up_btn.setEnabled(False)
        self.down_btn.setEnabled(False)

    def open_playlist(self, playlist_id: str) -> None:
        pl = self.store.get(playlist_id)
        if not pl:
            return
        self.source = ("playlist", playlist_id)
        self.source_label.setText(f"♫ {pl.name}")
        self._fill(pl.tracks)
        for b in (self.rm_btn, self.up_btn, self.down_btn):
            b.setEnabled(True)

    def _fill(self, paths: list[str]) -> None:
        self._all_paths = list(paths)
        self.tracks.setRowCount(0)
        self.tracks.setRowCount(len(paths))
        for r, p in enumerate(paths):
            info = track_info(p)
            num = QTableWidgetItem(str(r + 1))
            num.setData(Qt.UserRole, r)
            title = QTableWidgetItem(info.title)
            title.setData(Qt.UserRole, p)
            title.setToolTip(p)
            self.tracks.setItem(r, 0, num)
            self.tracks.setItem(r, 1, title)
            self.tracks.setItem(r, 2, QTableWidgetItem(info.artist))
            self.tracks.setItem(r, 3, QTableWidgetItem(fmt_time(info.duration_s) if info.duration_s else ""))
            n = self.store.hotcue_count(p)
            self.tracks.setItem(r, 4, QTableWidgetItem("\u25C6 " * n if n else ""))
            more = QTableWidgetItem(MORE)
            more.setTextAlignment(Qt.AlignCenter)
            more.setToolTip("Más opciones: añadir a una playlist, quitar, cargar\u2026")
            f = more.font()
            f.setPointSize(14)
            f.setBold(True)
            more.setFont(f)
            self.tracks.setItem(r, 5, more)
            if not Path(p).exists():
                red = QBrush(QColor("#ff6b6b"))
                for c in range(5):
                    it = self.tracks.item(r, c)
                    it.setForeground(red)
                    it.setToolTip(f"Archivo no encontrado:\n{p}\nUsa Biblioteca \u25B8 Buscar archivos perdidos.")
        self._apply_filter(self.search.text())

    def _apply_filter(self, text: str) -> None:
        t = text.lower().strip()
        for r in range(self.tracks.rowCount()):
            hay = " ".join((self.tracks.item(r, c).text() if self.tracks.item(r, c) else "") for c in (1, 2)).lower()
            self.tracks.setRowHidden(r, bool(t) and t not in hay)

    def _context(self, row: int):
        return (self.source[1], row) if self.source[0] == "playlist" else None

    def _load_row(self, row: int, deck: Optional[int]) -> None:
        item = self.tracks.item(row, 1)
        if item:
            self.load_requested.emit(-1 if deck is None else deck, item.data(Qt.UserRole), self._context(row))

    def load_selected(self, deck: int) -> None:
        rows = self._selected_rows()
        if rows:
            self._load_row(rows[0], deck)

    # ------------------------------------------------------------------ listas
    def reload_playlists(self) -> None:
        current = self.playlists.currentItem().data(PL_ROLE) if self.playlists.currentItem() else None
        self.playlists.clear()
        for p in self.store.playlists:
            it = QListWidgetItem(f"♫  {p.name}   ({len(p.tracks)})")
            it.setData(PL_ROLE, p.id)
            self.playlists.addItem(it)
            if p.id == current:
                self.playlists.setCurrentItem(it)

    def new_playlist(self) -> None:
        name, ok = QInputDialog.getText(self, "Nueva lista", "Nombre de la lista:")
        if ok and name.strip():
            pl = self.store.create(name)
            self.reload_playlists()
            self.playlists.setCurrentRow(self.playlists.count() - 1)
            self.open_playlist(pl.id)

    def rename_playlist(self) -> None:
        it = self.playlists.currentItem()
        if not it:
            return
        pl = self.store.get(it.data(PL_ROLE))
        name, ok = QInputDialog.getText(self, "Renombrar lista", "Nuevo nombre:", text=pl.name)
        if ok and name.strip():
            self.store.rename(pl.id, name)
            self.reload_playlists()
            if self.source == ("playlist", pl.id):
                self.open_playlist(pl.id)

    def delete_playlist(self) -> None:
        it = self.playlists.currentItem()
        if not it:
            return
        pl = self.store.get(it.data(PL_ROLE))
        if QMessageBox.question(self, "Eliminar lista",
                                f"¿Eliminar la lista «{pl.name}»? (Los archivos de audio NO se borran)") == QMessageBox.Yes:
            self.store.delete(pl.id)
            self.reload_playlists()
            if self.source == ("playlist", pl.id):
                self._show_folder(str(Path.home()))

    def _add_to_playlist(self, playlist_id: str, paths: list[str]) -> None:
        n = self.store.add_tracks(playlist_id, paths)
        self.reload_playlists()
        if self.source == ("playlist", playlist_id):
            self.open_playlist(playlist_id)
        self.status_message.emit(f"{n} pista(s) agregada(s) a «{self.store.get(playlist_id).name}».")

    def _files_dropped_on_tracks(self, paths: list[str]) -> None:
        if self.source[0] == "playlist":
            self._add_to_playlist(self.source[1], paths)

    def _add_selected_menu(self) -> None:
        paths = self.tracks.selected_paths()
        if not paths:
            self.status_message.emit("Selecciona una o más pistas primero.")
            return
        menu = QMenu(self)
        for p in self.store.playlists:
            menu.addAction(p.name, lambda *_, pid=p.id: self._add_to_playlist(pid, paths))
        menu.addSeparator()
        menu.addAction("+ Nueva lista…", lambda: self._new_with(paths))
        menu.exec(QCursor.pos())

    def _new_with(self, paths: list[str]) -> None:
        name, ok = QInputDialog.getText(self, "Nueva lista", "Nombre de la lista:")
        if ok and name.strip():
            pl = self.store.create(name)
            self._add_to_playlist(pl.id, paths)

    def _add_files_dialog(self) -> None:
        files = fd.open_files(self, "Agregar archivos de audio")
        if not files:
            return
        if self.source[0] == "playlist":
            self._add_to_playlist(self.source[1], files)
        else:
            self._add_selected_menu_for(files)

    def _add_selected_menu_for(self, files: list[str]) -> None:
        menu = QMenu(self)
        for p in self.store.playlists:
            menu.addAction(p.name, lambda *_, pid=p.id: self._add_to_playlist(pid, files))
        menu.addAction("+ Nueva lista…", lambda: self._new_with(files))
        menu.exec(QCursor.pos())

    def _selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.tracks.selectedIndexes()})

    def _remove_selected(self) -> None:
        if self.source[0] != "playlist":
            return
        self.store.remove_indices(self.source[1], self._selected_rows())
        self.open_playlist(self.source[1])
        self.reload_playlists()

    def _move_selected(self, step: int) -> None:
        if self.source[0] != "playlist":
            return
        rows = self._selected_rows()
        if len(rows) != 1:
            return
        r = rows[0]
        self.store.move(self.source[1], r, r + step)
        self.open_playlist(self.source[1])
        new = max(0, min(self.tracks.rowCount() - 1, r + step))
        self.tracks.selectRow(new)

    def _track_menu(self, pos) -> None:
        row = self.tracks.rowAt(pos.y())
        self._open_track_menu(row, self.tracks.viewport().mapToGlobal(pos))

    def _cell_clicked(self, row: int, col: int) -> None:
        self.set_focus(self.FOCUS_TRACKS)
        if col == 5:
            rect = self.tracks.visualItemRect(self.tracks.item(row, col))
            self._open_track_menu(row, self.tracks.viewport().mapToGlobal(rect.bottomLeft()))

    def _open_track_menu(self, row: int, global_pos) -> None:
        if row < 0:
            return
        if row not in self._selected_rows():
            self.tracks.selectRow(row)
        rows = self._selected_rows()
        paths = self.tracks.selected_paths()
        if not paths:
            return
        in_playlist = self.source[0] == "playlist"
        menu = build_track_menu(
            self, self.store, paths, status=self.status_message.emit,
            load=lambda d: self._load_row(rows[0], d),
            current_playlist=self.source[1] if in_playlist else None,
            remove_from_current=self._remove_selected if in_playlist else None)
        menu.exec(global_pos)

    def _on_store_changed(self, kind: str) -> None:
        if kind != "playlists":
            return
        self.reload_playlists()
        if self.source[0] == "playlist":
            if self.store.get(self.source[1]):
                rows = self._selected_rows()
                self.open_playlist(self.source[1])
                for r in rows:
                    if r < self.tracks.rowCount():
                        self.tracks.selectRow(r)
            else:
                self._show_folder(str(Path.home()))
        self.check_missing()

    # ------------------------------------------------------------------ biblioteca: guardado y mantenimiento
    def _flash_saved(self) -> None:
        self.saved_label.setText("\u2714 Guardado")
        self.saved_label.setStyleSheet("color:#3dff8a;")
        self._saved_timer.start()
        QTimer.singleShot(1500, lambda: self.saved_label.setStyleSheet(""))

    def refresh_current(self) -> None:
        if self.source[0] == "playlist":
            self.open_playlist(self.source[1])
        else:
            self._show_folder(self.source[1])

    def _build_library_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("Buscar archivos perdidos (reubicar)…", self.relocate_missing)
        m.addAction("Quitar de las listas las pistas no encontradas", self.remove_missing)
        m.addSeparator()
        m.addAction("Exportar la lista abierta a M3U…", self.export_m3u)
        m.addAction("Importar lista M3U…", self.import_m3u)
        m.addSeparator()
        m.addAction("Guardar copia de seguridad de la biblioteca…", self.export_backup)
        m.addAction("Restaurar copia de seguridad…", self.import_backup)
        m.addAction("Abrir carpeta de datos (copias automáticas)", self.open_data_folder)
        return m

    def check_missing(self) -> int:
        missing = [p for p in self.store.missing_paths()
                   if any(p in pl.tracks for pl in self.store.playlists)]
        if missing:
            self.missing_label.setText(f"\u26A0 {len(missing)} pista(s) de tus listas no se encuentran "
                                       "(se movieron, renombraron o borraron).")
            self.missing_bar.show()
        else:
            self.missing_bar.hide()
        return len(missing)

    def relocate_missing(self) -> None:
        if not self.store.missing_paths():
            QMessageBox.information(self, "Archivos perdidos", "Todas las pistas de la biblioteca están en su lugar.")
            return
        folder = fd.existing_dir(self, "¿Dónde está ahora tu música? (se buscará también en subcarpetas)")
        if not folder:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            found, still = self.store.relocate(folder, progress=QApplication.processEvents)
        finally:
            QApplication.restoreOverrideCursor()
        self.reload_playlists()
        self.refresh_current()
        self.check_missing()
        QMessageBox.information(self, "Archivos perdidos",
                                f"Reubicadas: {found} pista(s), con sus HOT CUEs.\nSiguen sin encontrarse: {still}.")

    def remove_missing(self) -> None:
        if QMessageBox.question(self, "Quitar pistas no encontradas",
                                "¿Quitar de todas las listas las pistas cuyo archivo ya no existe?") != QMessageBox.Yes:
            return
        n = self.store.remove_missing()
        self.reload_playlists()
        self.refresh_current()
        self.check_missing()
        self.status_message.emit(f"{n} pista(s) quitada(s) de las listas.")

    def export_m3u(self) -> None:
        if self.source[0] != "playlist":
            QMessageBox.information(self, "Exportar M3U", "Abre primero una lista de reproducción.")
            return
        pl = self.store.get(self.source[1])
        path, _ = fd.save_file(self, "Exportar lista", "lists", f"{pl.name}.m3u8", ["Lista M3U (*.m3u8 *.m3u)"])
        if path:
            n = self.store.export_m3u(pl.id, path)
            self.status_message.emit(f"Lista exportada ({n} pistas): {path}")

    def import_m3u(self) -> None:
        path = fd.open_file(self, "Importar lista M3U", "lists", "Lista M3U (*.m3u8 *.m3u)")
        if path:
            pl = self.store.import_m3u(path)
            self.reload_playlists()
            self.open_playlist(pl.id)
            self.check_missing()
            self.status_message.emit(f"Lista «{pl.name}» importada con {len(pl.tracks)} pistas.")

    def export_backup(self) -> None:
        import time as _t
        path, _ = fd.save_file(self, "Guardar copia de seguridad", "backup",
                               f"GrabaDeck-biblioteca-{_t.strftime('%Y%m%d')}.json", ["Biblioteca GrabaDeck (*.json)"])
        if path:
            self.store.export_backup(path)
            self.status_message.emit(f"Copia de seguridad guardada: {path}")

    def import_backup(self) -> None:
        path = fd.open_file(self, "Restaurar copia de seguridad", "backup", "Biblioteca GrabaDeck (*.json)")
        if not path:
            return
        if QMessageBox.question(self, "Restaurar", "Se reemplazarán tus listas y HOT CUEs actuales por los de la "
                                "copia (la versión actual se respalda antes). ¿Continuar?") != QMessageBox.Yes:
            return
        try:
            self.store.import_backup(path)
        except Exception as exc:
            QMessageBox.critical(self, "Restaurar", str(exc))
            return
        self.reload_playlists()
        self.refresh_current()
        self.check_missing()
        self.status_message.emit("Biblioteca restaurada.")

    def open_data_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.path.parent)))

    def refresh_cue_cell(self, path: str) -> None:
        n = self.store.hotcue_count(path)
        for r in range(self.tracks.rowCount()):
            it = self.tracks.item(r, 1)
            if it and it.data(Qt.UserRole) == path:
                self.tracks.setItem(r, 4, QTableWidgetItem("\u25C6 " * n if n else ""))

    # ------------------------------------------------------------------ unidades (USB, discos externos)
    def _build_fs_model(self) -> None:
        """(Re)crea el modelo del explorador: así aparecen las unidades conectadas después."""
        old = getattr(self, "fs", None)
        self.fs = QFileSystemModel(self)
        self.fs.setRootPath("")
        self.fs.setFilter(QDir.AllDirs | QDir.NoDotAndDotDot | QDir.Drives)
        self.tree.setModel(self.fs)
        for c in (1, 2, 3):
            self.tree.hideColumn(c)
        self.tree.selectionModel().currentChanged.connect(lambda *_: self._folder_timer.start())
        if old is not None:
            old.deleteLater()
        self._fill_drives()

    def _fill_drives(self) -> None:
        from .device_watcher import mounted_drives
        self.drive_combo.blockSignals(True)
        self.drive_combo.clear()
        self.drive_combo.addItem("Unidades\u2026", "")
        for root, name in sorted(mounted_drives().items()):
            label = name if root.rstrip("/\\") in name else f"{name} ({root.rstrip('/').rstrip(chr(92))})"
            self.drive_combo.addItem("\U0001F4BE " + label, root)
        self.drive_combo.blockSignals(False)

    def _go_to_drive(self, i: int) -> None:
        root = self.drive_combo.itemData(i)
        if root:
            idx = self.fs.index(root)
            self.tree.setCurrentIndex(idx)
            self.tree.scrollTo(idx)
            self.tree.expand(idx)
            self._show_folder(root)
            self.set_focus(self.FOCUS_TREE)
        self.drive_combo.setCurrentIndex(0)

    def on_drives_changed(self, added: list, removed: list) -> None:
        current = self.fs.filePath(self.tree.currentIndex()) if self.tree.currentIndex().isValid() else ""
        self._build_fs_model()
        gone = [r.split("|", 1)[1] for r in removed]
        if current and not any(current.startswith(g) for g in gone) and Path(current).exists():
            idx = self.fs.index(current)
            self.tree.setCurrentIndex(idx)
            self.tree.scrollTo(idx)
        msgs = [f"Unidad conectada: {a.split('|', 1)[0]}" for a in added]
        msgs += [f"Unidad desconectada: {r.split('|', 1)[0]}" for r in removed]
        if added:
            root = added[0].split("|", 1)[1]
            self.drive_combo.setCurrentIndex(max(0, self.drive_combo.findData(root)))
            msgs.append("elígela en «Unidades…» para ver su música")
            self.drive_combo.setCurrentIndex(0)
        if self.source[0] == "folder" and any(self.source[1].startswith(g) for g in gone):
            self._show_folder(str(Path.home()))
        self.status_message.emit(" · ".join(msgs))
