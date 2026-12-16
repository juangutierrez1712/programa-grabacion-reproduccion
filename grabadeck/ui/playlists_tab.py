"""Pestaña "Playlists": crear, renombrar, duplicar, ordenar y reproducir listas.

Reproducción continua (botones de modo):
  ⟳ Continuar         al terminar una canción sigue la siguiente de la lista
  🔁 Repetir lista     al terminar la lista vuelve a empezar (bucle)
  ⇥ Siguiente playlist al terminar la lista sigue con la playlist de abajo
  🔀 Aleatorio         orden aleatorio sin repetir

La perilla BROWSE del controlador también navega esta pestaña cuando está abierta:
girar = moverse; pulsar = entrar a la playlist / volver a la lista de playlists;
LOAD = cargar la canción seleccionada (o la primera de la playlist) en ese deck.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QMimeData, QModelIndex, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QCursor
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFileDialog, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..library.scanner import fmt_time, list_folder, track_info
from ..library.store import MIX_ID, LibraryStore
from ..player.decoder import is_audio
from .theme import set_lit, set_prop
from . import file_dialogs as fd
from .icons import icon
from .track_menu import MORE, build_track_menu, show_in_folder
from ..player.autoplay import group_of

PL_ROLE = Qt.UserRole + 1
COL_NOW, COL_NUM, COL_TITLE, COL_ARTIST, COL_DUR, COL_CUES, COL_MORE = range(7)


PL_MIME = "application/x-grabadeck-playlist"


def _local_paths(md) -> list[str]:
    return [u.toLocalFile() for u in md.urls() if u.isLocalFile()]


class _DropZone(QWidget):
    """Panel completo que acepta archivos/carpetas arrastrados desde el Explorador de
    Windows (también sobre títulos, botones o el espacio vacío del panel)."""
    paths_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.setDropAction(Qt.CopyAction)
            ev.accept()
            set_prop(self, "dropTarget", "true")

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.setDropAction(Qt.CopyAction)
            ev.accept()

    def dragLeaveEvent(self, ev):
        set_prop(self, "dropTarget", "false")

    def dropEvent(self, ev):
        set_prop(self, "dropTarget", "false")
        paths = _local_paths(ev.mimeData())
        if paths:
            self.paths_dropped.emit(paths)
        ev.setDropAction(Qt.CopyAction)   # copiar, nunca mover el archivo original
        ev.accept()


class _PlaylistList(QListWidget):
    """Lista de playlists: arrastrar una playlist arriba/abajo la reordena; soltar
    canciones o carpetas sobre una playlist las añade."""
    files_dropped = Signal(str, list)
    playlist_moved = Signal(str, int)      # id, nueva posición
    folders_dropped = Signal(list)         # carpetas soltadas en el espacio vacío -> nuevas playlists

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDropIndicatorShown(True)

    def mimeTypes(self):
        return [PL_MIME]

    def mimeData(self, items):
        md = QMimeData()
        if items:
            md.setData(PL_MIME, items[0].data(PL_ROLE).encode("utf-8"))
        return md

    def supportedDropActions(self):
        return Qt.MoveAction | Qt.CopyAction

    def _drop_index(self, ev) -> int:
        pos = ev.position().toPoint()
        it = self.itemAt(pos)
        if it is None:
            return self.count()
        r = self.row(it)
        return r + 1 if pos.y() > self.visualItemRect(it).center().y() else r

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasFormat(PL_MIME) or ev.mimeData().hasUrls():
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original

    def dragMoveEvent(self, ev):
        md = ev.mimeData()
        if md.hasFormat(PL_MIME):
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original
            super().dragMoveEvent(ev)       # dibuja la línea de inserción
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original
            return
        it = self.itemAt(ev.position().toPoint())
        if md.hasUrls():
            if it is not None:
                self.setCurrentItem(it)
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original
        else:
            ev.ignore()

    def dropEvent(self, ev):
        md = ev.mimeData()
        if md.hasFormat(PL_MIME):
            pid = bytes(md.data(PL_MIME)).decode("utf-8")
            self.playlist_moved.emit(pid, self._drop_index(ev))
            ev.setDropAction(Qt.CopyAction)   # el orden lo aplica la biblioteca, no Qt
            ev.accept()
            return
        it = self.itemAt(ev.position().toPoint())
        if it is not None:          # sobre una playlist: añadir las canciones (de carpetas también)
            self.files_dropped.emit(it.data(PL_ROLE), _paths_from(ev.mimeData()))
        else:                       # en el espacio vacío: cada carpeta se importa como playlist nueva
            self.folders_dropped.emit(_local_paths(ev.mimeData()))
        ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original


class _TrackTable(QTableWidget):
    """Tabla de canciones: se puede arrastrar hacia otro panel (playlist, Mix), soltar
    archivos en una posición concreta y reordenar arrastrando dentro de la misma tabla."""
    files_dropped = Signal(list, int)        # rutas, fila donde se soltó (-1 = al final)
    rows_moved = Signal(list, int)           # filas arrastradas, fila destino

    def __init__(self):
        super().__init__(0, 7)
        self.setHorizontalHeaderLabels(["", "#", "Título", "Artista", "Duración", "Hot cues", ""])
        self.verticalHeader().setVisible(False)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDropIndicatorShown(True)
        self.setMouseTracking(True)
        h = self.horizontalHeader()
        for c in (COL_NOW, COL_NUM, COL_DUR, COL_CUES, COL_MORE):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(COL_TITLE, QHeaderView.Stretch)
        h.setSectionResizeMode(COL_ARTIST, QHeaderView.Stretch)

    def selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.selectedIndexes()})

    def mimeTypes(self):
        return ["text/uri-list"]

    def mimeData(self, items):
        md = QMimeData()
        paths = [self.item(r, COL_TITLE).data(Qt.UserRole) for r in self.selected_rows() if self.item(r, COL_TITLE)]
        md.setUrls([QUrl.fromLocalFile(p) for p in paths])
        return md

    def supportedDropActions(self):
        return Qt.CopyAction | Qt.MoveAction

    def _drop_row(self, ev) -> int:
        pos = ev.position().toPoint()
        row = self.rowAt(pos.y())
        if row < 0:
            return -1
        rect = self.visualRect(self.model().index(row, 0))
        return row + 1 if pos.y() > rect.center().y() else row

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original

    def dropEvent(self, ev):
        row = self._drop_row(ev)
        if ev.source() is self:
            self.rows_moved.emit(self.selected_rows(), row if row >= 0 else self.rowCount())
        else:
            paths = _paths_from(ev.mimeData())
            if paths:
                self.files_dropped.emit(paths, row)
        ev.setDropAction(Qt.CopyAction)
        ev.accept()


def _paths_from(md) -> list[str]:
    out = []
    for u in md.urls():
        p = u.toLocalFile()
        if Path(p).is_dir():
            out += list_folder(p, recursive=True)
        elif is_audio(p):
            out.append(p)
    return out


class PlaylistsTab(QWidget):
    status_message = Signal(str)

    FOCUS_LISTS, FOCUS_TRACKS, FOCUS_MIX = 0, 1, 2

    def __init__(self, store: LibraryStore, player, parent=None):
        super().__init__(parent)
        self.store = store
        self.player = player               # PlayerTab (carga, cola, transporte)
        self.current_id: Optional[str] = None
        self.focus = self.FOCUS_LISTS

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        split = QSplitter(Qt.Horizontal)
        root.addWidget(split)

        # ================= izquierda: playlists
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 6, 0)
        title = QLabel("PLAYLISTS")
        title.setProperty("class", "title")
        ll.addWidget(title)
        row = QHBoxLayout()
        self.new_btn = self._btn(" Nueva", "Crear una playlist nueva", self.new_playlist, icon_name="plus")
        row.addWidget(self.new_btn)
        row.addWidget(self._btn("", "Renombrar", self.rename_playlist, 42, "edit"))
        row.addWidget(self._btn("", "Duplicar", self.duplicate_playlist, 42, "duplicate"))
        row.addWidget(self._btn("", "Eliminar (no borra los archivos de música)", self.delete_playlist, 42, "trash"))
        ll.addLayout(row)
        self.lists = _PlaylistList()
        self.lists.currentItemChanged.connect(self._on_list_changed)
        self.lists.itemDoubleClicked.connect(lambda *_: self.rename_playlist())
        self.lists.files_dropped.connect(self._add_to)
        self.lists.playlist_moved.connect(lambda pid, pos: self.store.move_playlist_to(pid, pos))
        self.lists.folders_dropped.connect(self.import_folders)
        self.lists.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lists.customContextMenuRequested.connect(self._list_menu)
        self.lists.itemClicked.connect(lambda *_: self.set_focus(self.FOCUS_LISTS))
        ll.addWidget(self.lists, 1)
        io = QHBoxLayout()
        io.addWidget(self._btn("", "Subir playlist (también puedes arrastrarla)", lambda: self._move_playlist(-1), 40, "up"))
        io.addWidget(self._btn("", "Bajar playlist (también puedes arrastrarla)", lambda: self._move_playlist(1), 40, "down"))
        io.addWidget(self._btn("Importar…", "Importar una carpeta de canciones como playlist "
                               "(la playlist tendrá el nombre de la carpeta)", self.import_folder, icon_name="folder"))
        io.addWidget(self._btn("Exportar…", "Exportar la playlist abierta a .m3u8", self.export_m3u))
        ll.addLayout(io)
        hint = QLabel("Arrastra una playlist para cambiar su orden. Suelta una carpeta aquí para "
                      "importarla como playlist, o canciones sobre una playlist para añadirlas.")
        hint.setWordWrap(True)
        hint.setProperty("class", "muted")
        ll.addWidget(hint)
        split.addWidget(left)

        # ================= derecha: canciones y reproducción
        right = _DropZone()
        right.paths_dropped.connect(self._dropped_on_center)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(6, 0, 0, 0)
        head = QHBoxLayout()
        self.pl_title = QLabel("Elige o crea una playlist")
        self.pl_title.setStyleSheet("font-size:18pt; font-weight:800;")
        head.addWidget(self.pl_title, 3)     # el nombre de la playlist tiene prioridad de espacio
        self.pl_info = QLabel("")
        self.pl_info.setProperty("class", "muted")
        head.addWidget(self.pl_info, 2)
        self.saved_label = QLabel("✔ Guardado automático")
        self.saved_label.setProperty("class", "muted")
        head.addWidget(self.saved_label)
        self.out_btn = QPushButton("\U0001F50A Salida")
        self.out_btn.setToolTip("Por dónde suenan las playlists y el Mix (la misma salida que en Reproducción).\n"
                                "Clic para cambiarla: altavoces, audífonos, controlador, HDMI, Bluetooth…")
        self.out_btn.setMaximumWidth(260)
        self.out_btn.clicked.connect(self._output_menu)
        head.addWidget(self.out_btn)
        player.output_changed.connect(self._show_output)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar en la playlist…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(110)
        self.search.setMaximumWidth(220)
        self.search.textChanged.connect(self._apply_filter)
        head.addWidget(self.search)
        rl.addLayout(head)

        # --- controles de reproducción PROPIOS del panel central
        self._mode_btns: dict[str, dict[str, QPushButton]] = {}
        self._deck_btns: dict[str, list[QPushButton]] = {}
        self._build_transport("playlist", rl)

        self.now_label = QLabel("")
        self.now_label.setStyleSheet("color:#9ad8ff;")
        rl.addWidget(self.now_label)

        # --- tabla
        self.table = _TrackTable()
        self.table.cellClicked.connect(self._cell_clicked)
        self.table.cellDoubleClicked.connect(lambda r, c: self.play_row(r) if c != COL_MORE else None)
        self.table.files_dropped.connect(lambda paths, row: self._add_to(self.current_id, paths, row))
        self.table.rows_moved.connect(lambda rows, dest: self._move_rows(self.current_id, self.table, rows, dest))
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(lambda pos: self._open_track_menu(
            self.table.rowAt(pos.y()), self.table.viewport().mapToGlobal(pos)))
        rl.addWidget(self.table, 1)

        bb = QHBoxLayout()
        bb.addWidget(self._btn("＋ Canciones…", "Añadir archivos de audio a la playlist", self.add_files))
        bb.addWidget(self._btn("＋ Carpeta…", "Añadir todas las canciones de una carpeta", self.add_folder))
        bb.addWidget(self._btn("", "Subir canción (también puedes arrastrarla)", lambda: self._move_track(-1), 40, "up"))
        bb.addWidget(self._btn("", "Bajar canción (también puedes arrastrarla)", lambda: self._move_track(1), 40, "down"))
        bb.addWidget(self._btn("Quitar", "Quitar las canciones seleccionadas de la playlist", self.remove_selected))
        sort_btn = QPushButton("Ordenar ▾")
        sm = QMenu(sort_btn)
        for key, label in (("titulo", "Por título"), ("artista", "Por artista"), ("duracion", "Por duración"),
                           ("archivo", "Por nombre de archivo"), ("invertir", "Invertir el orden"),
                           ("aleatorio", "Mezclar (aleatorio)")):
            sm.addAction(label, lambda *_, k=key: self._sort(k))
        sort_btn.setMenu(sm)
        bb.addStretch(1)
        rl.addLayout(bb)
        bb = QHBoxLayout()          # segunda fila
        bb.addWidget(sort_btn)
        bb.addWidget(self._btn("Quitar duplicados", "Deja una sola vez cada canción", self.remove_duplicates))
        bb.addStretch(1)
        bb.addWidget(self._btn("Cargar en A", "Cargar la canción seleccionada en el deck A", lambda: self.load_selected(0)))
        bb.addWidget(self._btn("Cargar en B", "Cargar la canción seleccionada en el deck B", lambda: self.load_selected(1)))
        rl.addLayout(bb)
        split.addWidget(right)
        split.addWidget(self._build_mix_panel())
        split.setSizes([250, 820, 520])
        split.setChildrenCollapsible(False)

        self._saved_timer = QTimer(self, singleShot=True, interval=1500)
        self._saved_timer.timeout.connect(lambda: (self.saved_label.setText("✔ Guardado automático"),
                                                   self.saved_label.setStyleSheet("")))
        store.subscribe(self._on_store_changed)
        player.now_playing_changed.connect(lambda *_: self._refresh_now_playing())
        self.reload_lists()
        if self.lists.count():
            self.lists.setCurrentRow(0)
        self.set_focus(self.FOCUS_LISTS)

    # ------------------------------------------------------------------ utilidades
    def _btn(self, text, tip, fn, width=None, icon_name: str = "") -> QPushButton:
        b = QPushButton(text)
        b.setToolTip(tip)
        b.clicked.connect(fn)
        if icon_name:
            b.setIcon(icon(icon_name))
            b.setIconSize(QSize(20, 20))
        if width:
            b.setFixedWidth(width)
        return b

    # ------------------------------------------------------------------ salida de audio
    def _show_output(self, text: str) -> None:
        fm = self.out_btn.fontMetrics()
        self.out_btn.setText(fm.elidedText(text, Qt.ElideRight, 230))
        self.out_btn.setToolTip(f"Las playlists y el Mix suenan por: {text}\nClic para cambiar la salida de audio.")

    def _output_menu(self) -> None:
        from ..devices import pretty
        from ..player.engine import default_output_name
        P = self.player
        menu = QMenu(self)
        cur = P.engine.device_name
        default = default_output_name()
        act = menu.addAction(("\u2714 " if not cur else "    ") + "Predeterminada de Windows"
                             + (f" (ahora: {pretty(default)})" if default else ""))
        act.triggered.connect(lambda *_: P.select_output(""))
        menu.addSeparator()
        for i in range(P.out_combo.count()):
            label = P.out_combo.itemData(i)
            if not label:
                continue
            dev = P._outputs.get(label)
            text = ("\u2714 " if label == cur else "    ") + (dev.display(show_api=False) if dev else P.out_combo.itemText(i))
            a = menu.addAction(text)
            a.triggered.connect(lambda *_, l=label: P.select_output(l))
        menu.addSeparator()
        menu.addAction("Buscar salidas de nuevo", lambda: P._refresh_outputs(announce=True))
        menu.exec(self.out_btn.mapToGlobal(self.out_btn.rect().bottomLeft()))

    # ------------------------------------------------------------------ controles por panel
    def _build_transport(self, group: str, parent_layout) -> None:
        """Botones de reproducción de UN panel (central o Mix). Solo controlan lo que
        suena desde ese panel; nunca la música del otro."""
        is_mix = group == "mix"
        name = "el Mix" if is_mix else "esta playlist"
        row1 = QHBoxLayout()
        play = QPushButton("\u25B6  Reproducir")
        play.setObjectName("bigPlay")
        play.setToolTip(f"Reproduce {name} desde la canción seleccionada en este panel (o desde la primera)")
        play.clicked.connect(self.play_mix_selected if is_mix else self.play_selected)
        row1.addWidget(play)
        row1.addWidget(QLabel("en"))
        grp = QButtonGroup(self)
        btns = []
        for d in (0, 1):
            b = QPushButton("Deck " + "AB"[d])
            b.setCheckable(True)
            b.setProperty("deck", str(d))
            b.setToolTip(f"Deck donde suena {name}")
            grp.addButton(b, d)
            row1.addWidget(b)
            btns.append(b)
        grp.idClicked.connect(lambda d, g=group: self._set_deck(g, d))
        btns[self._deck_of(group)].setChecked(True)
        self._deck_btns[group] = btns
        transport = QHBoxLayout()
        for icon_name, tip, action in (("prev", "Canción anterior", "prev"),
                                       ("playpause", "Pausar / reanudar", "toggle"),
                                       ("next", "Canción siguiente", "next")):
            b = QPushButton()
            b.setIcon(icon(icon_name))
            b.setIconSize(QSize(24, 24))
            b.setFixedSize(52, 36)
            b.setToolTip(f"{tip} ({name})")
            b.clicked.connect(lambda *_, g=group, a=action: self._transport(g, a))
            transport.addWidget(b)
        if is_mix:
            row1.addStretch(1)
            parent_layout.addLayout(row1)
            transport.addStretch(1)
            parent_layout.addLayout(transport)
        else:
            row1.addSpacing(10)
            row1.addLayout(transport)
            row1.addStretch(1)
            parent_layout.addLayout(row1)
        modes = QHBoxLayout()
        ap = self.player.autoplay
        self._mode_btns[group] = {}
        options = [("repeat_one", "Bucle canción", "loop_song", "La canción que suena se repite una y otra vez"),
                   ("repeat", "Bucle lista", "loop_list",
                    f"Al terminar la última canción, {name} vuelve a empezar desde la primera")]
        if not is_mix:
            options.append(("system", "Bucle sistema", "loop_system",
                            "Al terminar la playlist sigue con la primera canción de la siguiente; "
                            "tras la última playlist vuelve a la primera"))
        for key, text, icon_name, tip in options:
            b = QPushButton(" " + text)
            b.setIcon(icon(icon_name))
            b.setIconSize(QSize(22, 22))
            b.setCheckable(True)
            b.setChecked(ap.mode(key, group))
            b.setToolTip(tip + ".\nSin ningún bucle activado, la lista suena en orden y se detiene al final.")
            b.toggled.connect(lambda on, g=group, k=key: self._set_mode(g, k, on))
            modes.addWidget(b)
            self._mode_btns[group][key] = b
        modes.addStretch(1)
        parent_layout.addLayout(modes)

    def _deck_of(self, group: str) -> int:
        return int(self.player.autoplay.cfg.get("mix_deck" if group == "mix" else "deck", 0))

    @property
    def deck(self) -> int:
        return self._deck_of("playlist")

    @property
    def mix_deck(self) -> int:
        return self._deck_of("mix")

    def _set_deck(self, group: str, d: int) -> None:
        self.player.autoplay.cfg["mix_deck" if group == "mix" else "deck"] = d
        self.player.settings.save()

    def _set_mode(self, group: str, key: str, on: bool) -> None:
        ap = self.player.autoplay
        ap.set_mode(group, key, on)
        for k, b in self._mode_btns[group].items():     # los bucles son excluyentes
            b.blockSignals(True)
            b.setChecked(ap.mode(k, group))
            b.blockSignals(False)
        self.player.settings.save()
        names = {"repeat_one": "Bucle canción", "repeat": "Bucle lista", "system": "Bucle sistema"}
        where = "Mix" if group == "mix" else "playlists"
        active = ap.active_mode(group)
        if active:
            self.status_message.emit(f"{names[active]} activado ({where}).")
        else:
            self.status_message.emit(f"Sin bucle ({where}): la lista suena en orden y se detiene al final.")
        self._refresh_now_playing()

    def _panel_deck(self, group: str) -> Optional[int]:
        """Deck que está sonando música de este panel (o None)."""
        ap, decks = self.player.autoplay, self.player.engine.decks
        cands = []
        for d in (0, 1):
            c = ap.current(d)
            if c and group_of(c.playlist_id) == group and decks[d].loaded and decks[d].path == c.path:
                cands.append(d)
        if not cands:
            return None
        playing = [d for d in cands if decks[d].playing]
        return (playing or cands)[0]

    def _transport(self, group: str, action: str) -> None:
        d = self._panel_deck(group)
        if action == "toggle":
            if d is None:          # nada de este panel está sonando: empezar a reproducirlo
                (self.play_mix_selected if group == "mix" else self.play_selected)()
            else:
                self.player.toggle_deck(d)
            return
        if d is None:
            what = "El Mix" if group == "mix" else "Esta playlist"
            self.status_message.emit(f"{what} no está sonando: pulsa \u25B6 Reproducir.")
            return
        self.player.queue_step(d, -1 if action == "prev" else 1)

    def _on_store_changed(self, kind: str) -> None:
        self.saved_label.setText("✔ Guardado")
        self.saved_label.setStyleSheet("color:#3dff8a;")
        self._saved_timer.start()
        if kind == "playlists":
            self.reload_lists()
            self._fill_tracks(keep_selection=True)
            self._fill_mix(keep_selection=True)
        elif kind == "cues":
            self._refresh_cues()

    # ------------------------------------------------------------------ playlists
    def reload_lists(self) -> None:
        self.lists.blockSignals(True)
        self.lists.clear()
        for p in self.store.playlists:
            it = QListWidgetItem(f"♫  {p.name}")
            it.setData(PL_ROLE, p.id)
            it.setToolTip(f"{len(p.tracks)} canciones")
            self.lists.addItem(it)
            if p.id == self.current_id:
                self.lists.setCurrentItem(it)
        self.lists.blockSignals(False)
        if self.current_id and not self.store.get(self.current_id):
            self.current_id = None
            if self.lists.count():
                self.lists.setCurrentRow(0)
            else:
                self._fill_tracks()

    def _on_list_changed(self, cur, _prev) -> None:
        self.current_id = cur.data(PL_ROLE) if cur else None
        self.search.clear()
        self._fill_tracks()

    def select_playlist(self, pid: str) -> None:
        for i in range(self.lists.count()):
            if self.lists.item(i).data(PL_ROLE) == pid:
                self.lists.setCurrentRow(i)
                return

    def new_playlist(self) -> None:
        name, ok = QInputDialog.getText(self, "Nueva playlist", "Nombre de la playlist:")
        if ok and name.strip():
            pl = self.store.create(name)
            self.select_playlist(pl.id)

    def rename_playlist(self) -> None:
        pl = self.store.get(self.current_id) if self.current_id else None
        if not pl:
            return
        name, ok = QInputDialog.getText(self, "Renombrar playlist", "Nuevo nombre:", text=pl.name)
        if ok and name.strip():
            self.store.rename(pl.id, name)

    def duplicate_playlist(self) -> None:
        if self.current_id:
            copy = self.store.duplicate(self.current_id)
            if copy:
                self.select_playlist(copy.id)

    def delete_playlist(self) -> None:
        pl = self.store.get(self.current_id) if self.current_id else None
        if not pl:
            return
        if QMessageBox.question(self, "Eliminar playlist",
                                f"¿Eliminar la playlist «{pl.name}»?\nLos archivos de música NO se borran.") == QMessageBox.Yes:
            for d in (0, 1):
                c = self.player.autoplay.current(d)
                if c and c.playlist_id == pl.id:
                    self.player.autoplay.clear(d)
            self.store.delete(pl.id)

    def _move_playlist(self, step: int) -> None:
        if self.current_id:
            self.store.move_playlist(self.current_id, step)

    def _list_menu(self, pos) -> None:
        it = self.lists.itemAt(pos)
        if not it:
            menu = QMenu(self)
            menu.addAction("＋ Nueva playlist…", self.new_playlist)
            menu.addAction("Importar carpeta como playlist…", self.import_folder)
            menu.addAction("Importar lista M3U…", self.import_m3u)
            menu.exec(self.lists.viewport().mapToGlobal(pos))
            return
        self.lists.setCurrentItem(it)
        menu = QMenu(self)
        menu.addAction("▶ Reproducir", lambda: self.play_row(0))
        menu.addAction("Renombrar…", self.rename_playlist)
        menu.addAction("Duplicar", self.duplicate_playlist)
        menu.addAction("Exportar M3U…", self.export_m3u)
        menu.addSeparator()
        menu.addAction("Eliminar…", self.delete_playlist)
        menu.exec(self.lists.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ importar carpetas
    @staticmethod
    def _expand(paths: list[str]) -> list[str]:
        out = []
        for p in paths:
            if Path(p).is_dir():
                out += list_folder(p, recursive=True)
            elif is_audio(p):
                out.append(p)
        return out

    def _unique_name(self, name: str) -> str:
        names = {p.name for p in self.store.playlists}
        if name not in names:
            return name
        k = 2
        while f"{name} ({k})" in names:
            k += 1
        return f"{name} ({k})"

    def import_folder(self) -> None:
        """Botón «Importar…»: elegir una carpeta que contenga solo audios."""
        folder = fd.pick_playlist_folder(self)
        if folder:
            self.import_folders([folder])

    def import_folders(self, folders: list[str]) -> None:
        """Cada carpeta (solo con audios, sin subcarpetas) se vuelve una playlist con su nombre."""
        done, problems, last = [], [], None
        for folder in folders:
            if not Path(folder).is_dir():
                continue
            ok, msg, _n = fd.folder_status(folder)
            if not ok:
                problems.append(msg)
                continue
            pl = self.store.create(self._unique_name(Path(folder).name))
            self.store.add_tracks(pl.id, list_folder(folder))
            done.append(f"«{pl.name}» ({len(pl.tracks)} canciones)")
            last = pl
        if last:
            self.select_playlist(last.id)
            self.status_message.emit("Playlist importada: " + ", ".join(done))
        if problems:
            QMessageBox.information(self, "Importar playlist",
                                    "No se importaron estas carpetas:\n\n" + "\n".join(problems)
                                    + "\n\nSolo se pueden importar carpetas que contengan archivos de audio "
                                      "y ninguna subcarpeta.")
        elif not done and folders:
            self.status_message.emit("Suelta carpetas para crear playlists, o canciones sobre una playlist.")

    def _dropped_on_center(self, paths: list[str]) -> None:
        if self.current_id:
            self._add_to(self.current_id, self._expand(paths))
        elif any(Path(p).is_dir() for p in paths):
            self.import_folders([p for p in paths if Path(p).is_dir()])
        else:
            QMessageBox.information(self, "Playlists", "Primero crea o elige una playlist para añadir las canciones.")

    def import_m3u(self) -> None:
        path = fd.open_file(self, "Importar lista M3U", "lists", "Lista M3U (*.m3u8 *.m3u)")
        if path:
            pl = self.store.import_m3u(path)
            self.select_playlist(pl.id)
            self.status_message.emit(f"Playlist «{pl.name}» importada con {len(pl.tracks)} canciones.")

    def export_m3u(self) -> None:
        pl = self.store.get(self.current_id) if self.current_id else None
        if not pl:
            return
        path, _ = fd.save_file(self, "Exportar playlist", "lists", f"{pl.name}.m3u8", ["Lista M3U (*.m3u8 *.m3u)"])
        if path:
            n = self.store.export_m3u(pl.id, path)
            self.status_message.emit(f"Playlist exportada ({n} canciones): {path}")

    # ------------------------------------------------------------------ canciones
    def _tracks(self) -> list[str]:
        pl = self.store.get(self.current_id) if self.current_id else None
        return pl.tracks if pl else []

    def _populate(self, table: QTableWidget, tracks: list[str]) -> float:
        """Llena una tabla de canciones; devuelve la duración total."""
        table.setRowCount(0)
        table.setRowCount(len(tracks))
        total = 0.0
        red = QBrush(QColor("#ff6b6b"))
        for r, p in enumerate(tracks):
            info = track_info(p)
            total += info.duration_s
            items = [QTableWidgetItem(""), QTableWidgetItem(str(r + 1)), QTableWidgetItem(info.title),
                     QTableWidgetItem(info.artist), QTableWidgetItem(fmt_time(info.duration_s) if info.duration_s else ""),
                     QTableWidgetItem(""), QTableWidgetItem(MORE)]
            items[COL_TITLE].setData(Qt.UserRole, p)
            items[COL_TITLE].setToolTip(f"{info.artist} — {info.title}\n{p}" if info.artist else p)
            items[COL_MORE].setTextAlignment(Qt.AlignCenter)
            items[COL_MORE].setToolTip("Más opciones: añadir al Mix o a una playlist, quitar, cargar\u2026")
            f = items[COL_MORE].font()
            f.setPointSize(14)
            f.setBold(True)
            items[COL_MORE].setFont(f)
            if not Path(p).exists():
                for it in items[:COL_MORE]:
                    it.setForeground(red)
                items[COL_TITLE].setToolTip(f"Archivo no encontrado:\n{p}")
            for c, it in enumerate(items):
                table.setItem(r, c, it)
        return total

    def _fill_tracks(self, keep_selection: bool = False) -> None:
        rows = self._selected_rows() if keep_selection else []
        tracks = self._tracks()
        pl = self.store.get(self.current_id) if self.current_id else None
        self.pl_title.setText(pl.name if pl else "Elige o crea una playlist")
        total = self._populate(self.table, tracks)
        self._refresh_cues()
        self.pl_info.setText(f"   {len(tracks)} canciones · {fmt_time(total)}" if pl else "")
        self._apply_filter(self.search.text())
        self._refresh_now_playing()
        for r in rows:
            if r < self.table.rowCount():
                self.table.selectRow(r)

    def _refresh_cues(self) -> None:
        for table in (self.table, getattr(self, "mix_table", None)):
            if table is None:
                continue
            for r in range(table.rowCount()):
                it = table.item(r, COL_TITLE)
                if it:
                    n = self.store.hotcue_count(it.data(Qt.UserRole))
                    table.item(r, COL_CUES).setText("\u25C6 " * n if n else "")

    def _apply_filter(self, text: str) -> None:
        t = text.lower().strip()
        for r in range(self.table.rowCount()):
            hay = f"{self.table.item(r, COL_TITLE).text()} {self.table.item(r, COL_ARTIST).text()}".lower()
            self.table.setRowHidden(r, bool(t) and t not in hay)

    def _refresh_now_playing(self) -> None:
        lines = []
        playing_rows, mix_rows = {}, {}
        for d in (0, 1):
            c = self.player.autoplay.current(d)
            dk = self.player.engine.decks[d]
            if c and dk.loaded and dk.path == c.path:
                pl = self.store.get(c.playlist_id)
                if not pl:
                    continue
                nxt = None if self.player.autoplay.mode_for("repeat_one", c.playlist_id) else self.player.autoplay.peek(d)
                info = track_info(c.path)
                line = f"Deck {'AB'[d]} ▸ {pl.name} ({c.index + 1}/{len(pl.tracks)}): {info.title}"
                if nxt:
                    line += f"   ·   siguiente: {track_info(nxt).title}"
                lines.append(line)
                if c.playlist_id == self.current_id:
                    playing_rows[c.index] = "AB"[d]
        self.now_label.setText("\n".join(lines))
        for r in range(self.table.rowCount()):
            it = self.table.item(r, COL_NOW)
            mark = playing_rows.get(r)
            it.setText(f"▶{mark}" if mark else "")
            it.setForeground(QBrush(QColor("#3dff8a")))

    def _selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.table.selectedIndexes()})

    def _selected_paths(self) -> list[str]:
        tracks = self._tracks()
        return [tracks[r] for r in self._selected_rows() if r < len(tracks)]

    def _cell_clicked(self, row: int, col: int) -> None:
        self.set_focus(self.FOCUS_TRACKS)
        if col == COL_MORE:
            rect = self.table.visualItemRect(self.table.item(row, col))
            self._open_track_menu(row, self.table.viewport().mapToGlobal(rect.bottomLeft()))

    def _open_track_menu(self, row: int, global_pos) -> None:
        if row < 0 or not self.current_id:
            return
        if row not in self._selected_rows():
            self.table.selectRow(row)
        rows = self._selected_rows()
        paths = self._selected_paths()
        pid = self.current_id
        menu = build_track_menu(
            self, self.store, paths, status=self.status_message.emit,
            load=lambda d: self.player.load_track(d, paths[0], (pid, rows[0])),
            current_playlist=pid,
            remove_from_current=lambda: self.store.remove_indices(pid, rows),
            play_from_here=lambda: self.play_row(rows[0]))
        menu.exec(global_pos)

    def play_row(self, row: int) -> None:
        if self.current_id and 0 <= row < len(self._tracks()):
            self.player.play_playlist(self.deck, self.current_id, row)

    def play_selected(self) -> None:
        rows = self._selected_rows()
        if not self.current_id or not self._tracks():
            self.status_message.emit("La playlist está vacía: añade canciones primero.")
            return
        self.play_row(rows[0] if rows else 0)

    def load_selected(self, deck: int) -> None:
        rows = self._selected_rows()
        if self.current_id and rows:
            self.player.load_track(deck, self._tracks()[rows[0]], (self.current_id, rows[0]))

    def _add_to(self, pid: Optional[str], paths: list[str], row: int = -1) -> None:
        if not pid:
            QMessageBox.information(self, "Playlists", "Primero crea o elige una playlist.")
            return
        n = self.store.insert_tracks(pid, paths, None if row < 0 else row,
                                     allow_duplicates=(pid == MIX_ID))
        pl = self.store.get(pid)
        self.status_message.emit(f"{n} canción(es) añadida(s) a «{pl.name}»"
                                 + (f" ({len(paths) - n} ya estaban)." if n < len(paths) else "."))

    def add_files(self) -> None:
        if not self.current_id:
            QMessageBox.information(self, "Playlists", "Primero crea o elige una playlist.")
            return
        files = fd.open_files(self, "Añadir canciones")
        if files:
            self._add_to(self.current_id, files)

    def add_folder(self) -> None:
        if not self.current_id:
            QMessageBox.information(self, "Playlists", "Primero crea o elige una playlist.")
            return
        folder = fd.existing_dir(self, "Añadir carpeta (incluye subcarpetas)")
        if folder:
            self._add_to(self.current_id, list_folder(folder, recursive=True))

    def remove_selected(self) -> None:
        rows = self._selected_rows()
        if self.current_id and rows:
            self.store.remove_indices(self.current_id, rows)

    def _move_track(self, step: int) -> None:
        rows = self._selected_rows()
        if not self.current_id or len(rows) != 1:
            return
        r = rows[0]
        new = max(0, min(len(self._tracks()) - 1, r + step))
        self.store.move(self.current_id, r, new)
        self.table.clearSelection()
        self.table.selectRow(new)

    def _sort(self, key: str) -> None:
        if self.current_id:
            self.store.sort(self.current_id, key)

    def remove_duplicates(self) -> None:
        if self.current_id:
            n = self.store.remove_duplicates(self.current_id)
            self.status_message.emit(f"{n} duplicado(s) quitado(s).")

    # ------------------------------------------------------------------ perilla BROWSE / LOAD
    def set_focus(self, which: int) -> None:
        self.focus = which
        set_prop(self.lists, "browseFocus", "true" if which == self.FOCUS_LISTS else "false")
        set_prop(self.table, "browseFocus", "true" if which == self.FOCUS_TRACKS else "false")
        if hasattr(self, "mix_table"):
            set_prop(self.mix_table, "browseFocus", "true" if which == self.FOCUS_MIX else "false")

    def _move_in_table(self, table: QTableWidget, delta: int) -> None:
        visible = [r for r in range(table.rowCount()) if not table.isRowHidden(r)]
        if not visible:
            return
        rows = sorted({i.row() for i in table.selectedIndexes()})
        cur = visible.index(rows[0]) if rows and rows[0] in visible else (-1 if delta > 0 else len(visible))
        r = visible[max(0, min(len(visible) - 1, cur + int(delta)))]
        table.selectRow(r)
        table.scrollToItem(table.item(r, COL_TITLE))

    def browse_turn(self, delta: int) -> None:
        if self.focus == self.FOCUS_LISTS:
            n = self.lists.count()
            if n:
                self.lists.setCurrentRow(max(0, min(n - 1, self.lists.currentRow() + int(delta))))
        elif self.focus == self.FOCUS_TRACKS:
            self._move_in_table(self.table, delta)
        else:
            self._move_in_table(self.mix_table, delta)

    def browse_press(self) -> None:
        """Pulsar: playlists → sus canciones; canciones o Mix → volver a las playlists."""
        if self.focus == self.FOCUS_LISTS:
            if self.table.rowCount():
                self.set_focus(self.FOCUS_TRACKS)
                if not self._selected_rows():
                    self.table.selectRow(0)
        else:
            self.set_focus(self.FOCUS_LISTS)

    def browse_back(self) -> None:
        """SHIFT + pulsar: recorre los tres paneles (playlists → canciones → Mix)."""
        nxt = {self.FOCUS_LISTS: self.FOCUS_TRACKS, self.FOCUS_TRACKS: self.FOCUS_MIX,
               self.FOCUS_MIX: self.FOCUS_LISTS}[self.focus]
        self.set_focus(nxt)
        if nxt == self.FOCUS_MIX and self.mix_table.rowCount() and not self.mix_table.selectedIndexes():
            self.mix_table.selectRow(0)

    def load_from_controller(self, deck: int) -> None:
        if self.focus == self.FOCUS_MIX:
            rows = self.mix_table.selected_rows()
            if not self.store.mix.tracks:
                self.status_message.emit("El Mix está vacío.")
                return
            row = rows[0] if rows else 0
            self.player.load_track(deck, self.store.mix.tracks[row], (MIX_ID, row))
            return
        if not self.current_id or not self._tracks():
            self.status_message.emit("Elige una playlist con canciones.")
            return
        rows = self._selected_rows()
        row = rows[0] if (self.focus == self.FOCUS_TRACKS and rows) else 0
        if self.focus == self.FOCUS_LISTS:
            self.set_focus(self.FOCUS_TRACKS)
            self.table.selectRow(0)
        self.player.load_track(deck, self._tracks()[row], (self.current_id, row))

    # ------------------------------------------------------------------ MIX (lista temporal)
    def _build_mix_panel(self) -> QWidget:
        box = _DropZone()
        box.paths_dropped.connect(lambda paths: self._add_to(MIX_ID, self._expand(paths)))
        box.setObjectName("mixPanel")
        box.setStyleSheet("#mixPanel { background:#14171d; border-left:1px solid #2a2f3a; }")
        ml = QVBoxLayout(box)
        ml.setContentsMargins(10, 0, 0, 0)
        head = QHBoxLayout()
        t = QLabel("MIX")
        t.setStyleSheet("font-size:18pt; font-weight:800; color:#c06bff;")
        head.addWidget(t)
        self.mix_info = QLabel("")
        self.mix_info.setProperty("class", "muted")
        head.addWidget(self.mix_info, 1)
        ml.addLayout(head)
        sub = QLabel("Lista temporal: no se guarda. Arrastra canciones aquí o usa \u22EE \u2192 «Añadir al Mix».")
        sub.setWordWrap(True)
        sub.setProperty("class", "muted")
        ml.addWidget(sub)

        self._build_transport("mix", ml)

        self.mix_table = _TrackTable()
        self.mix_table.setColumnHidden(COL_ARTIST, True)
        self.mix_table.setColumnHidden(COL_CUES, True)
        self.mix_table.cellClicked.connect(self._mix_cell_clicked)
        self.mix_table.cellDoubleClicked.connect(lambda r, c: self.play_mix_row(r) if c != COL_MORE else None)
        self.mix_table.files_dropped.connect(lambda paths, row: self._add_to(MIX_ID, paths, row))
        self.mix_table.rows_moved.connect(lambda rows, dest: self._move_rows(MIX_ID, self.mix_table, rows, dest))
        self.mix_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.mix_table.customContextMenuRequested.connect(lambda pos: self._open_mix_menu(
            self.mix_table.rowAt(pos.y()), self.mix_table.viewport().mapToGlobal(pos)))
        ml.addWidget(self.mix_table, 1)
        self.mix_empty = QLabel("\u2795  Suelta canciones aquí")
        self.mix_empty.setAlignment(Qt.AlignCenter)
        self.mix_empty.setStyleSheet("color:#5b6372; font-size:12pt; padding:10px; "
                                     "border:2px dashed #343b48; border-radius:10px;")
        ml.addWidget(self.mix_empty)

        bb = QHBoxLayout()
        bb.addWidget(self._btn("", "Subir (también puedes arrastrarla)", lambda: self._mix_step(-1), 40, "up"))
        bb.addWidget(self._btn("", "Bajar (también puedes arrastrarla)", lambda: self._mix_step(1), 40, "down"))
        bb.addWidget(self._btn("Quitar", "Quitar las canciones seleccionadas del Mix", self._mix_remove))
        bb.addWidget(self._btn("Vaciar", "Quitar todo del Mix", self._mix_clear))
        bb.addStretch(1)
        ml.addLayout(bb)
        bb = QHBoxLayout()          # segunda fila
        bb.addWidget(self._btn("Mezclar", "Ordenar el Mix al azar", lambda: self.store.sort(MIX_ID, "aleatorio")))
        bb.addStretch(1)
        bb.addWidget(self._btn(" Guardar\u2026",
                               "Si te gustó la secuencia, guárdala como una playlist permanente",
                               self._mix_save, icon_name="save"))
        ml.addLayout(bb)
        self._fill_mix()
        return box

    def _fill_mix(self, keep_selection: bool = False) -> None:
        rows = self.mix_table.selected_rows() if keep_selection else []
        tracks = self.store.mix.tracks
        total = self._populate(self.mix_table, tracks)
        self.mix_info.setText(f"   {len(tracks)} canciones · {fmt_time(total)}" if tracks else "   vacío")
        self.mix_empty.setVisible(not tracks)
        self._refresh_now_playing()
        for r in rows:
            if r < self.mix_table.rowCount():
                self.mix_table.selectRow(r)

    def play_mix_row(self, row: int) -> None:
        if 0 <= row < len(self.store.mix.tracks):
            self.player.play_playlist(self.mix_deck, MIX_ID, row)

    def play_mix_selected(self) -> None:
        if not self.store.mix.tracks:
            self.status_message.emit("El Mix está vacío: arrastra canciones o usa \u22EE \u2192 «Añadir al Mix».")
            return
        rows = self.mix_table.selected_rows()
        self.play_mix_row(rows[0] if rows else 0)

    def _mix_cell_clicked(self, row: int, col: int) -> None:
        self.set_focus(self.FOCUS_MIX)
        if col == COL_MORE:
            rect = self.mix_table.visualItemRect(self.mix_table.item(row, col))
            self._open_mix_menu(row, self.mix_table.viewport().mapToGlobal(rect.bottomLeft()))

    def _open_mix_menu(self, row: int, global_pos) -> None:
        if row < 0:
            return
        if row not in self.mix_table.selected_rows():
            self.mix_table.selectRow(row)
        rows = self.mix_table.selected_rows()
        paths = [self.store.mix.tracks[r] for r in rows if r < len(self.store.mix.tracks)]
        if not paths:
            return
        menu = build_track_menu(
            self, self.store, paths, status=self.status_message.emit,
            load=lambda d: self.player.load_track(d, paths[0], (MIX_ID, rows[0])),
            current_playlist=MIX_ID,
            remove_from_current=lambda: self.store.remove_indices(MIX_ID, rows),
            play_from_here=lambda: self.play_mix_row(rows[0]))
        menu.exec(global_pos)

    def _move_rows(self, pid: Optional[str], table: QTableWidget, rows: list[int], dest: int) -> None:
        if not pid or not rows:
            return
        new = self.store.move_rows(pid, rows, dest)
        table.clearSelection()
        for r in range(new, new + len(rows)):
            if r < table.rowCount():
                table.selectRow(r)

    def _mix_step(self, step: int) -> None:
        rows = self.mix_table.selected_rows()
        if len(rows) != 1:
            return
        r = rows[0]
        new = max(0, min(len(self.store.mix.tracks) - 1, r + step))
        self.store.move(MIX_ID, r, new)
        self.mix_table.clearSelection()
        self.mix_table.selectRow(new)

    def _mix_remove(self) -> None:
        rows = self.mix_table.selected_rows()
        if rows:
            self.store.remove_indices(MIX_ID, rows)

    def _mix_clear(self) -> None:
        if self.store.mix.tracks and QMessageBox.question(
                self, "Vaciar Mix", "¿Quitar todas las canciones del Mix?") == QMessageBox.Yes:
            self.store.clear_tracks(MIX_ID)

    def _mix_save(self) -> None:
        if not self.store.mix.tracks:
            self.status_message.emit("El Mix está vacío.")
            return
        name, ok = QInputDialog.getText(self, "Guardar Mix", "Nombre de la nueva playlist:")
        if ok and name.strip():
            pl = self.store.mix_to_playlist(name)
            self.select_playlist(pl.id)
            self.status_message.emit(f"Mix guardado como la playlist «{pl.name}».")
