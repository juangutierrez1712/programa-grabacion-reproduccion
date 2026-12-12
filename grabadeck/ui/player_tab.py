"""Pestaña de reproducción: 2 decks + mezclador + biblioteca + integración con el controlador."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPushButton, QSlider, QSplitter,
                               QVBoxLayout, QWidget)

from ..library.scanner import track_info
from ..library.store import LibraryStore
from ..midi.controller import MidiController, list_input_ports
from ..midi.mapping import Mapping
from ..player.decoder import decode, overview_peaks
from ..player.engine import AudioEngine
from ..settings import Settings
from .deck_widget import DeckWidget
from .library_panel import LibraryPanel
from .theme import set_prop


class _Loader(QObject):
    done = Signal(int, str, object, object, str)   # deck, ruta, audio, picos, error


class PlayerTab(QWidget):
    status_message = Signal(str)

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        ps = settings.section("player")
        self.store = LibraryStore()
        self.engine = AudioEngine(ps.get("output_device", ""))
        self.engine.master = float(ps.get("master_volume", 1.0))
        self.loader = _Loader()
        self.loader.done.connect(self._on_loaded)
        self._loading = [False, False]
        self._blink = False
        self._blink_count = 0

        # ---------------- controlador MIDI
        ms = settings.section("midi")
        try:
            mapping = Mapping.load(ms.get("mapping", "pioneer_ddj_flx4_400.json"))
        except Exception:
            mapping = Mapping({"name": "vacío"})
        self.midi = MidiController(mapping, self)
        self.midi.action.connect(self._on_midi)
        self.midi.connection_changed.connect(self._on_midi_connection)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        # barra superior: controlador
        bar = QHBoxLayout()
        self.midi_led = QLabel("●")
        self.midi_led.setStyleSheet("color:#5b6372; font-size:14pt;")
        bar.addWidget(self.midi_led)
        self.midi_label = QLabel("Controlador: no conectado")
        bar.addWidget(self.midi_label)
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(240)
        bar.addWidget(self.port_combo)
        b = QPushButton("Conectar")
        b.clicked.connect(self._connect_selected)
        bar.addWidget(b)
        self.learn_btn = QPushButton("MIDI Learn…")
        self.learn_btn.clicked.connect(self._open_learn)
        bar.addWidget(self.learn_btn)
        bar.addStretch(1)
        root.addLayout(bar)

        # decks + mezclador
        decks = QHBoxLayout()
        tr = float(ps.get("tempo_range", 0.08))
        self.deck_widgets = [DeckWidget(self.engine.decks[0], tr), DeckWidget(self.engine.decks[1], tr)]
        for dw in self.deck_widgets:
            dw.hotcue_changed.connect(self._save_cues)
            dw.file_dropped.connect(self.load_track)
            dw.setObjectName("deckPanel")
            dw.setStyleSheet("#deckPanel { background:#1a1d24; border-radius:10px; }")
        decks.addWidget(self.deck_widgets[0], 1)

        mixer = QVBoxLayout()
        mixer.addWidget(QLabel("MASTER"), alignment=Qt.AlignHCenter)
        self.master = QSlider(Qt.Vertical)
        self.master.setRange(0, 1000)
        self.master.setValue(int(self.engine.master * 1000))
        self.master.valueChanged.connect(self._set_master)
        mixer.addWidget(self.master, 1, alignment=Qt.AlignHCenter)
        mixer.addWidget(QLabel("A  ↔  B"), alignment=Qt.AlignHCenter)
        self.xfader = QSlider(Qt.Horizontal)
        self.xfader.setRange(0, 1000)
        self.xfader.setValue(500)
        self.xfader.setFixedWidth(150)
        self.xfader.valueChanged.connect(lambda v: setattr(self.engine, "crossfader", v / 1000))
        mixer.addWidget(self.xfader)
        decks.addLayout(mixer)
        decks.addWidget(self.deck_widgets[1], 1)

        split = QSplitter(Qt.Vertical)
        top = QWidget()
        top.setLayout(decks)
        split.addWidget(top)
        self.library = LibraryPanel(self.store, ps.get("last_folder") or str(Path.home()))
        self.library.load_requested.connect(self.load_track)
        self.library.status_message.connect(self.status_message)
        split.addWidget(self.library)
        split.setSizes([340, 460])
        root.addWidget(split, 1)

        # refresco de UI + LEDs a ~30 Hz
        self.timer = QTimer(self, interval=33)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        # detección de conexión/desconexión del controlador
        self.hotplug = QTimer(self, interval=2000)
        self.hotplug.timeout.connect(self._hotplug)
        self.hotplug.start()

    # ------------------------------------------------------------------ arranque / cierre
    def start(self) -> None:
        if not self.engine.start():
            self.status_message.emit(self.engine.error)
        self._refresh_ports()
        port = self.midi.find_port(self.settings.section("midi").get("port", ""))
        if port:
            self.midi.open(port)

    def shutdown(self) -> None:
        for d in self.engine.decks:
            if d.loaded:
                self.store.save_cues(d.path, d.cue_point / d.sr, d.hotcues)
        self.timer.stop()
        self.midi.close()
        self.engine.stop()
        ps = self.settings.section("player")
        ps["master_volume"] = self.engine.master
        if self.library.source[0] == "folder":
            ps["last_folder"] = self.library.source[1]

    def _set_master(self, v: int) -> None:
        self.engine.master = v / 1000

    # ------------------------------------------------------------------ carga de pistas
    def load_track(self, deck: int, path: str) -> None:
        if deck < 0:  # automático: el deck que no está sonando
            a, b = self.engine.decks
            deck = 1 if a.playing and not b.playing else 0
        dk = self.engine.decks[deck]
        if dk.playing:
            self.status_message.emit(f"El deck {'AB'[deck]} está sonando: páusalo antes de cargar otra pista.")
            return
        if self._loading[deck]:
            return
        if dk.loaded:
            self.store.save_cues(dk.path, dk.cue_point / dk.sr, dk.hotcues)
        self._loading[deck] = True
        self.deck_widgets[deck].title.setText("Cargando…")
        self.deck_widgets[deck].artist.setText(Path(path).name)
        sr = self.engine.sr

        def work():
            try:
                audio = decode(path, sr)
                self.loader.done.emit(deck, path, audio, overview_peaks(audio), "")
            except Exception as exc:
                self.loader.done.emit(deck, path, None, None, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_loaded(self, deck: int, path: str, audio, peaks, error: str) -> None:
        self._loading[deck] = False
        if error or audio is None:
            self.status_message.emit(f"No se pudo cargar {Path(path).name}: {error}")
            return
        info = track_info(path)
        cue, hot = self.store.cues_for(path)
        self.engine.decks[deck].load(audio, path, info.title, info.artist, cue, hot)
        self.deck_widgets[deck].wave.set_peaks(peaks)
        self.midi.load_animation(deck)
        self.status_message.emit(f"Deck {'AB'[deck]}: {info.title}")

    def _save_cues(self, deck: int) -> None:
        d = self.engine.decks[deck]
        if d.loaded:
            self.store.save_cues(d.path, d.cue_point / d.sr, d.hotcues)

    # ------------------------------------------------------------------ MIDI
    def _refresh_ports(self) -> None:
        current = self.port_combo.currentText()
        self.port_combo.clear()
        ports = list_input_ports()
        self.port_combo.addItems(ports or ["(no se encontraron dispositivos MIDI)"])
        if current in ports:
            self.port_combo.setCurrentText(current)
        elif self.midi.port_name in ports:
            self.port_combo.setCurrentText(self.midi.port_name)

    def _connect_selected(self) -> None:
        name = self.port_combo.currentText()
        if name and not name.startswith("("):
            if self.midi.open(name):
                self.settings.section("midi")["port"] = name
            else:
                self.status_message.emit("No se pudo abrir el puerto MIDI. ¿Está abierto en rekordbox/Serato? Ciérralos e intenta de nuevo.")

    def _hotplug(self) -> None:
        ports = list_input_ports()
        if [self.port_combo.itemText(i) for i in range(self.port_combo.count())] != ports:
            self._refresh_ports()
        if self.midi.is_connected() and self.midi.port_name not in ports:
            self.midi.close()
        elif not self.midi.is_connected():
            port = self.midi.find_port(self.settings.section("midi").get("port", ""))
            if port:
                self.midi.open(port)

    def _on_midi_connection(self, name: str) -> None:
        if name:
            self.midi_label.setText(f"Controlador: {name}  ·  mapeo «{self.midi.mapping.name}»")
            self.midi_led.setStyleSheet("color:#3dff8a; font-size:14pt;")
            self.status_message.emit(f"Controlador conectado: {name}")
            for d in (0, 1):
                if self.engine.decks[d].loaded:
                    self.midi.load_animation(d)
        else:
            self.midi_label.setText("Controlador: no conectado")
            self.midi_led.setStyleSheet("color:#5b6372; font-size:14pt;")

    def _on_midi(self, action: str, deck: int, index: int, value: float, mode: str) -> None:
        decks = self.engine.decks
        dk = decks[deck] if 0 <= deck < 2 else decks[0]
        dw = self.deck_widgets[deck] if 0 <= deck < 2 else self.deck_widgets[0]
        pressed = value > 0
        if action == "play" and pressed:
            dk.toggle_play()
        elif action == "cue":
            dk.cue_press() if pressed else dk.cue_release()
        elif action == "hotcue":
            dw.flash_pad(index, pressed)
            if pressed:
                if dk.hotcue_press(index) == "set":
                    self._save_cues(deck)
            else:
                dk.hotcue_release(index)
        elif action == "hotcue_clear" and pressed:
            dk.hotcue_clear(index)
            self._save_cues(deck)
        elif action == "jog":
            dk.jog(int(value), mode or "bend")
        elif action == "tempo":
            v = (value - 0.5) * 2.0
            if self.settings.section("player").get("invert_tempo"):
                v = -v
            dw.set_tempo_from_controller(v)
        elif action == "volume":
            dw.set_volume_from_controller(value)
        elif action == "crossfader":
            self.xfader.setValue(int(value * 1000))
        elif action == "load" and pressed:
            self.library.load_from_controller(deck)
        elif action == "browse_turn":
            self.library.browse_turn(int(value))
        elif action == "browse_press" and pressed:
            self.library.browse_press()
        elif action == "browse_press_shift" and pressed:
            self.library.browse_back()

    def _open_learn(self) -> None:
        from .midi_learn import MidiLearnDialog
        dlg = MidiLearnDialog(self.midi, self.settings, self)
        dlg.exec()

    # ------------------------------------------------------------------ refresco + LEDs
    def _tick(self) -> None:
        self._blink_count = (self._blink_count + 1) % 16
        self._blink = self._blink_count < 8          # ~2 Hz
        for i, (dk, dw) in enumerate(zip(self.engine.decks, self.deck_widgets)):
            dw.refresh(self._blink)
            if self.midi.is_connected():
                self.midi.led("play", i, dk.playing or (dk.loaded and self._blink))
                self.midi.led("cue", i, dk.loaded and not dk.playing and (dk.at_cue() or self._blink))
                for h in range(8):
                    self.midi.led("hotcue", i, dk.loaded and dk.hotcues[h] is not None, index=h)
                self.midi.vu(i, min(1.0, dk.peak) if dk.playing else 0.0)
