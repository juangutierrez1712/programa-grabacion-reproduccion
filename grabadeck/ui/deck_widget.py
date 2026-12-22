"""Vista de un deck: título, tiempos, forma de onda, transporte, 8 HOT CUEs, volumen y tempo."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QVBoxLayout, QWidget)

from ..library.scanner import fmt_time
from ..player.deck import N_HOTCUES, N_PHYSICAL_HOTCUES, Deck
from .theme import ACCENT_A, ACCENT_B, set_lit, set_prop
from .widgets import WaveformOverview


class DeckWidget(QWidget):
    hotcue_changed = Signal(int)         # deck index (para guardar cues)
    volume_changed = Signal(int, float)
    tempo_changed = Signal(int, float)

    def __init__(self, deck: Deck, tempo_range: float = 0.08, parent=None):
        super().__init__(parent)
        self.deck = deck
        self.tempo_range = tempo_range
        d = deck.index
        accent = ACCENT_A if d == 0 else ACCENT_B
        self._blink = False
        self.setAcceptDrops(True)

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        main = QVBoxLayout()
        root.addLayout(main, 1)

        head = QHBoxLayout()
        badge = QLabel("A" if d == 0 else "B")
        badge.setFixedSize(30, 30)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(f"background:{accent}; color:#0b0d10; font-weight:800; border-radius:6px; font-size:13pt;")
        head.addWidget(badge)
        titles = QVBoxLayout()
        self.title = QLabel("—")
        self.title.setProperty("class", "title")
        self.artist = QLabel("")
        self.artist.setProperty("class", "muted")
        titles.addWidget(self.title)
        titles.addWidget(self.artist)
        self.queue_label = QLabel("")
        self.queue_label.setStyleSheet("color:#9ad8ff; font-size:9pt;")
        titles.addWidget(self.queue_label)
        head.addLayout(titles, 1)
        self.time = QLabel("0:00")
        self.time.setProperty("class", "big")
        self.remain = QLabel("-0:00")
        self.remain.setProperty("class", "muted")
        tbox = QVBoxLayout()
        tbox.addWidget(self.time, alignment=Qt.AlignRight)
        tbox.addWidget(self.remain, alignment=Qt.AlignRight)
        head.addLayout(tbox)
        main.addLayout(head)

        self.wave = WaveformOverview(accent)
        self.wave.setMinimumHeight(36)
        self.wave.setMaximumHeight(46)
        self.wave.setToolTip("Toda la canción: clic para saltar. Usa el waveform grande de arriba para el scrubbing.")
        self.wave.seek_requested.connect(lambda f: self.deck.seek(f * self.deck.duration_s))
        main.addWidget(self.wave)

        transport = QHBoxLayout()
        self.cue_btn = QPushButton("CUE")
        self.play_btn = QPushButton("▶ / ❚❚")
        for b in (self.cue_btn, self.play_btn):
            b.setProperty("role", "transport")
            b.setProperty("deck", str(d))
            b.setMinimumWidth(90)
        self.cue_btn.pressed.connect(self.deck.cue_press)
        self.cue_btn.released.connect(self.deck.cue_release)
        self.play_btn.clicked.connect(self.deck.toggle_play)
        transport.addWidget(self.cue_btn)
        transport.addWidget(self.play_btn)
        transport.addStretch(1)
        hint = QLabel("Pads: clic = crear/saltar · clic derecho = borrar · 1-8 también en el controlador")
        hint.setProperty("class", "muted")
        transport.addWidget(hint)
        main.addLayout(transport)

        pads = QGridLayout()
        pads.setSpacing(4)
        self.pads: list[QPushButton] = []
        for i in range(N_HOTCUES):
            b = QPushButton(str(i + 1))
            b.setProperty("pad", "true")
            b.setProperty("deck", str(d))
            if i >= N_PHYSICAL_HOTCUES:
                b.setProperty("padExtra", "true")      # 9-16: sin botón físico en el controlador
                b.setToolTip(f"HOT CUE {i + 1} (solo con clic) · clic = crear/saltar · clic derecho = borrar")
            else:
                b.setToolTip(f"HOT CUE {i + 1} (clic o pad {i + 1} del controlador) · clic derecho = borrar")
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.pressed.connect(lambda *_, i=i: self._pad_press(i))
            b.released.connect(lambda *_, i=i: self.deck.hotcue_release(i))
            b.customContextMenuRequested.connect(lambda _pos, i=i: self._pad_clear(i))
            pads.addWidget(b, i // 8, i % 8)       # fila de arriba 1-8, fila de abajo 9-16
            self.pads.append(b)
        main.addLayout(pads)

        side = QVBoxLayout()
        side.addWidget(QLabel("VOL"), alignment=Qt.AlignHCenter)
        self.vol = QSlider(Qt.Vertical)
        self.vol.setRange(0, 1000)
        self.vol.setValue(1000)
        self.vol.valueChanged.connect(lambda v: self._set_volume(v / 1000))
        side.addWidget(self.vol, 1, alignment=Qt.AlignHCenter)
        root.addLayout(side)

        tside = QVBoxLayout()
        self.tempo_label = QLabel("0.0%")
        tside.addWidget(self.tempo_label, alignment=Qt.AlignHCenter)
        self.tempo = QSlider(Qt.Vertical)
        self.tempo.setRange(-1000, 1000)
        self.tempo.setValue(0)
        self.tempo.setInvertedAppearance(True)
        self.tempo.valueChanged.connect(lambda v: self._set_tempo(v / 1000))
        tside.addWidget(self.tempo, 1, alignment=Qt.AlignHCenter)
        reset = QPushButton("0")
        reset.setFixedWidth(34)
        reset.clicked.connect(lambda: self.tempo.setValue(0))
        tside.addWidget(reset, alignment=Qt.AlignHCenter)
        root.addLayout(tside)

    # ------------------------------------------------------------------ arrastrar y soltar
    file_dropped = Signal(int, str)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.setDropAction(Qt.CopyAction); ev.accept()   # copiar, nunca mover el archivo original

    def dropEvent(self, ev):
        urls = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        if urls:
            self.file_dropped.emit(self.deck.index, urls[0])

    # ------------------------------------------------------------------ acciones
    def _pad_press(self, i: int) -> None:
        if self.deck.hotcue_press(i) == "set":
            self.hotcue_changed.emit(self.deck.index)

    def _pad_clear(self, i: int) -> None:
        self.deck.hotcue_clear(i)
        self.hotcue_changed.emit(self.deck.index)

    def _set_volume(self, v: float) -> None:
        self.deck.volume = v
        self.volume_changed.emit(self.deck.index, v)

    def _set_tempo(self, v: float) -> None:
        """v en -1..1 (posición del fader)."""
        self.deck.tempo = 1.0 + v * self.tempo_range
        self.tempo_label.setText(f"{v * self.tempo_range * 100:+.1f}%")

    def set_volume_from_controller(self, v: float) -> None:
        self.vol.blockSignals(True)
        self.vol.setValue(int(v * 1000))
        self.vol.blockSignals(False)
        self.deck.volume = v

    def set_tempo_from_controller(self, v: float) -> None:
        self.tempo.setValue(int(v * 1000))

    def set_queue_text(self, text: str) -> None:
        if self.queue_label.text() != text:
            self.queue_label.setText(text)

    def flash_pad(self, i: int, on: bool) -> None:
        set_prop(self.pads[i], "flash", "true" if on else "false")

    # ------------------------------------------------------------------ refresco (timer de la UI)
    def refresh(self, blink: bool) -> None:
        dk = self.deck
        if dk.loaded:
            self.title.setText(dk.title or "—")
            self.artist.setText(dk.artist)
            pos, dur = dk.position_s, dk.duration_s
            self.time.setText(fmt_time(pos))
            self.remain.setText("-" + fmt_time(max(0.0, dur - pos)))
            frac = pos / dur if dur else 0
            self.wave.set_markers(frac, dk.cue_point / dk.sr / dur if dur else None,
                                  [None if h is None else h / dur for h in dk.hotcues])
        else:
            self.title.setText("—")
            self.artist.setText("Gira BROWSE y pulsa LOAD, o arrastra una pista aquí")
            self.time.setText("0:00")
            self.remain.setText("-0:00")
        # Brillo de botones (mismas reglas que los LEDs del controlador)
        set_lit(self.play_btn, dk.is_playing or (dk.loaded and blink))
        set_lit(self.cue_btn, dk.loaded and not dk.is_playing and (dk.at_cue() or blink))
        for i, b in enumerate(self.pads):
            set_lit(b, dk.loaded and dk.hotcues[i] is not None)
