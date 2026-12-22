"""Pestaña de reproducción: 2 decks + mezclador + biblioteca + integración con el controlador."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QSlider, QSplitter,
                               QVBoxLayout, QWidget)

from ..library.scanner import fmt_time, track_info
from ..library.store import LibraryStore
from ..midi.controller import MidiController, list_input_ports
from ..midi.mapping import Mapping
from ..player.autoplay import AutoPlay
from ..player.decoder import WAVE_BINS_PER_S, analyze_waveform, decode, overview_peaks
from ..player.engine import (AudioEngine, active_output_name, default_output_name, find_device,
                              list_output_devices, refresh_devices)
from ..settings import Settings
from .deck_widget import DeckWidget
from .library_panel import LibraryPanel
from .scroll_wave import ScrollingWaveform
from .theme import set_lit, set_prop


class _Loader(QObject):
    done = Signal(int, str, object, object, str)   # deck, ruta, audio, extras, error
    preloaded = Signal(int, str, int, object, object)  # deck, ruta, sr, audio, extras


class PlayerTab(QWidget):
    status_message = Signal(str)
    now_playing_changed = Signal(int)
    output_changed = Signal(str)          # salida activa (para mostrarla en otras pestañas)
    manage_playlists = Signal()

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        ps = settings.section("player")
        self.store = LibraryStore()
        self.engine = AudioEngine(ps.get("output_device", ""), int(ps.get("output_channel_offset", 0)))
        self.engine.master = float(ps.get("master_volume", 1.0))
        self.loader = _Loader()
        self.loader.done.connect(self._on_loaded)
        self.loader.preloaded.connect(self._on_preloaded)
        self.autoplay = AutoPlay(self.store, settings.data.setdefault("playlists", {}))
        self._play_after = [False, False]
        self._queue_done = [False, False]
        self._preload: dict[int, dict] = {}
        self._preloading = ["", ""]
        self._fail_count = [0, 0]
        self.browse_provider = None           # la ventana principal decide qué lista navega BROWSE
        self._loading = [False, False]
        self._load_sr = [0, 0]
        self._outputs = {}
        self._last_cues = [None, None]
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

        # barra de salida de audio
        out = QHBoxLayout()
        out.addWidget(QLabel("\U0001F50A Salida de audio:"))
        self.out_combo = QComboBox()
        self.out_combo.setMinimumWidth(300)
        self.out_combo.setToolTip("Dispositivo por el que suenan los decks. Elige el de tu controlador "
                                  "(marcado con \U0001F39B) para usar sus salidas MASTER/BOOTH.")
        out.addWidget(self.out_combo, 1)
        out.addWidget(QLabel("Canales:"))
        self.pair_combo = QComboBox()
        self.pair_combo.setToolTip("En los controladores Pioneer: 1-2 = MASTER, 3-4 = AUDÍFONOS (normalmente).")
        out.addWidget(self.pair_combo)
        apply_btn = QPushButton("Aplicar")
        apply_btn.clicked.connect(self._apply_output)
        out.addWidget(apply_btn)
        refresh_btn = QPushButton("\u21BB")
        refresh_btn.setToolTip("Buscar dispositivos de audio de nuevo (después de conectar el controlador)")
        refresh_btn.clicked.connect(lambda: self._refresh_outputs(announce=True))
        out.addWidget(refresh_btn)
        self.all_apis = QCheckBox("Todas las API")
        self.all_apis.setToolTip("Muestra también las otras vías de Windows (MME, DirectSound, WDM-KS) para la\n"
                                 "misma salida. Normalmente no hace falta: WASAPI es la recomendada.")
        self.all_apis.setChecked(bool(settings.section("player").get("show_all_apis", False)))
        self.all_apis.toggled.connect(lambda on: (self.settings.section("player").__setitem__("show_all_apis", on),
                                                  self._fill_outputs()))
        out.addWidget(self.all_apis)
        self.out_info = QLabel("")
        self.out_info.setProperty("class", "muted")
        out.addWidget(self.out_info)
        self.out_combo.currentIndexChanged.connect(self._fill_pairs)
        root.addLayout(out)

        # barra de vista: mostrar/ocultar secciones + mini decks cuando están ocultos
        view = QHBoxLayout()
        view.addWidget(QLabel("Vista:"))
        ps_view = settings.section("player")
        self.waves_toggle = QPushButton()
        self.decks_toggle = QPushButton()
        for b, tip in ((self.waves_toggle, "Mostrar u ocultar las ondas grandes (scrubbing)"),
                       (self.decks_toggle, "Mostrar u ocultar los decks: CUE, PLAY, HOT CUEs, volumen y tempo")):
            b.setCheckable(True)
            b.setToolTip(tip)
            view.addWidget(b)
        browse_btn = QPushButton("\u2922 Solo explorador")
        browse_btn.setToolTip("Oculta ondas y decks para tener todo el espacio para navegar tus archivos")
        browse_btn.clicked.connect(lambda: (self.waves_toggle.setChecked(False), self.decks_toggle.setChecked(False)))
        view.addWidget(browse_btn)
        mix_btn = QPushButton("\u2921 Todo")
        mix_btn.setToolTip("Muestra ondas y decks")
        mix_btn.clicked.connect(lambda: (self.waves_toggle.setChecked(True), self.decks_toggle.setChecked(True)))
        view.addWidget(mix_btn)
        view.addSpacing(16)
        # mini decks (visibles cuando los decks están ocultos)
        self.mini = QWidget()
        ml = QHBoxLayout(self.mini)
        ml.setContentsMargins(0, 0, 0, 0)
        self.mini_play, self.mini_info = [], []
        for d in (0, 1):
            pb = QPushButton("\u25B6")
            pb.setFixedWidth(40)
            pb.setProperty("deck", str(d))
            pb.setToolTip(f"Reproducir / pausar deck {'AB'[d]}")
            pb.clicked.connect(lambda *_, dd=d: self.toggle_deck(dd))
            lbl = QLabel("")
            lbl.setStyleSheet(f"color:{'#2fb8ff' if d == 0 else '#ff8a3d'}; font-weight:600;")
            lbl.setMinimumWidth(0)
            ml.addWidget(pb)
            ml.addWidget(lbl, 1)
            self.mini_play.append(pb)
            self.mini_info.append(lbl)
        view.addWidget(self.mini, 1)
        view.addStretch(0)
        root.addLayout(view)

        # decks + mezclador
        decks = QHBoxLayout()
        tr = float(ps.get("tempo_range", 0.08))
        self.deck_widgets = [DeckWidget(self.engine.decks[0], tr), DeckWidget(self.engine.decks[1], tr)]
        for dw in self.deck_widgets:
            dw.hotcue_changed.connect(self._save_cues)
            dw.file_dropped.connect(lambda d, p: self.load_track(d, p))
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
        # waveforms con zoom (estilo Serato), uno por deck, a todo lo ancho
        waves_box = QWidget()
        wl = QHBoxLayout(waves_box)
        wl.setContentsMargins(0, 0, 0, 0)
        stack = QVBoxLayout()
        stack.setSpacing(3)
        self.waves = [ScrollingWaveform(self.engine.decks[0], "#2fb8ff"),
                      ScrollingWaveform(self.engine.decks[1], "#ff8a3d")]
        for wv in self.waves:
            stack.addWidget(wv, 1)
        wl.addLayout(stack, 1)
        zoom = QVBoxLayout()
        zin = QPushButton("+")
        zin.setToolTip("Acercar (más detalle)")
        zout = QPushButton("−")
        zout.setToolTip("Alejar")
        for b, step in ((zin, -1), (zout, 1)):
            b.setFixedWidth(34)
            b.clicked.connect(lambda _=False, st=step: [w.zoom(st) for w in self.waves])
            zoom.addWidget(b)
        zoom.addStretch(1)
        wl.addLayout(zoom)
        split.addWidget(waves_box)
        self.waves_box = waves_box
        top = QWidget()
        top.setLayout(decks)
        split.addWidget(top)
        self.decks_box = top
        self.library = LibraryPanel(self.store, ps.get("last_folder") or str(Path.home()))
        self.library.load_requested.connect(lambda d, p, ctx: self.load_track(d, p, ctx))
        self.library.status_message.connect(self.status_message)
        self.library.manage_requested.connect(self.manage_playlists)
        split.addWidget(self.library)
        split.setSizes([190, 290, 330])
        self.split = split
        self.waves_toggle.toggled.connect(lambda on: self._show_section("waves", on))
        self.decks_toggle.toggled.connect(lambda on: self._show_section("decks", on))
        self.waves_toggle.setChecked(bool(ps_view.get("show_waves", True)))
        self.decks_toggle.setChecked(bool(ps_view.get("show_decks", True)))
        self._show_section("waves", self.waves_toggle.isChecked())
        self._show_section("decks", self.decks_toggle.isChecked())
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
    def _start_engine(self) -> bool:
        """Abre la salida elegida; si falla, prueba la predeterminada de Windows para no
        quedarse nunca sin sonido."""
        if self.engine.start():
            return True
        err = self.engine.error
        if self.engine.device_name:
            self.engine.device_name, self.engine.channel_offset = "", 0
            if self.engine.start():
                self.status_message.emit(f"{err} — Se usa la salida predeterminada de Windows.")
                return True
        self.status_message.emit(err)
        return False

    def start(self) -> None:
        self._start_engine()
        self._fill_outputs()
        self._update_out_info()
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
    def load_track(self, deck: int, path: str, context=None, play: bool = False,
                   force: bool = False, queue: str = "") -> bool:
        """Carga ``path`` en el deck.

        context: (playlist_id, índice) si la canción viene de una playlist (activa la cola).
        play:    reproducir al terminar de cargar.  force: cargar aunque el deck esté sonando.
        queue:   "keep" para no tocar la cola (avance automático/anterior/siguiente).
        """
        if deck < 0:  # automático: el deck que no está sonando
            a, b = self.engine.decks
            deck = 1 if a.playing and not b.playing else 0
        if not Path(path).exists():
            self.status_message.emit(f"No se encuentra el archivo «{Path(path).name}». Usa Biblioteca \u25B8 "
                                     "Buscar archivos perdidos.")
            return False
        dk = self.engine.decks[deck]
        if dk.playing and not force:
            self.status_message.emit(f"El deck {'AB'[deck]} está sonando: páusalo antes de cargar otra pista.")
            return False
        if self._loading[deck]:
            return False
        if dk.loaded:
            self.store.save_cues(dk.path, dk.cue_point / dk.sr, dk.hotcues)
        if queue != "keep":
            if context:
                self.autoplay.start(deck, context[0], int(context[1]))
            else:
                self.autoplay.clear(deck)
        self._play_after[deck] = play
        self._queue_done[deck] = False
        self._loading[deck] = True
        self.deck_widgets[deck].title.setText("Cargando…")
        self.deck_widgets[deck].artist.setText(Path(path).name)
        sr = self.engine.sr
        self._load_sr[deck] = sr
        pre = self._preload.pop(deck, None)
        if pre and pre["path"] == path:   # ya precargada: cambio instantáneo
            self._load_sr[deck] = pre["sr"]
            self._on_loaded(deck, path, pre["audio"], pre["extras"], "")
            return True

        def work():
            try:
                audio = decode(path, sr)
                self.loader.done.emit(deck, path, audio, self._analyze(audio, sr), "")
            except Exception as exc:
                self.loader.done.emit(deck, path, None, None, str(exc))

        threading.Thread(target=work, daemon=True).start()
        return True

    @staticmethod
    def _analyze(audio, sr) -> dict:
        amp, rgb = analyze_waveform(audio, sr)
        return {"peaks": overview_peaks(audio), "amp": amp, "rgb": rgb}

    def _on_loaded(self, deck: int, path: str, audio, extras, error: str) -> None:
        self._loading[deck] = False
        if error or audio is None:
            self.status_message.emit(f"No se pudo cargar {Path(path).name}: {error}")
            # dentro de una cola: intentar con la siguiente (máximo 5 seguidas)
            if self._play_after[deck] and self.autoplay.current(deck) and self._fail_count[deck] < 5:
                self._fail_count[deck] += 1
                QTimer.singleShot(50, lambda: self.queue_step(deck, 1))
            return
        self._fail_count[deck] = 0
        if self._load_sr[deck] != self.engine.sr:   # la salida cambió mientras se cargaba
            import soxr
            audio = soxr.resample(audio, self._load_sr[deck], self.engine.sr, quality="HQ").astype("float32")
        info = track_info(path)
        cue, hot = self.store.cues_for(path)
        dk = self.engine.decks[deck]
        dk.load(audio, path, info.title, info.artist, cue, hot)
        self.deck_widgets[deck].wave.set_peaks(extras["peaks"])
        self.waves[deck].set_data(extras["amp"], extras["rgb"], WAVE_BINS_PER_S)
        self.midi.load_animation(deck)
        if self._play_after[deck]:
            dk.seek(0.0)   # en reproducción continua cada canción empieza desde el principio
            dk.play()
        self.status_message.emit(f"Deck {'AB'[deck]}: {info.title}")
        self.now_playing_changed.emit(deck)

    # ------------------------------------------------------------------ cola / playlists
    def play_playlist(self, deck: int, playlist_id: str, index: int) -> None:
        path = self.autoplay.start(deck, playlist_id, index)
        if not path:
            return
        if not Path(path).exists():
            nxt = self.autoplay.advance(deck)
            if not nxt:
                self.status_message.emit("No hay canciones disponibles en la playlist.")
                return
            path = nxt[0]
        self.load_track(deck, path, play=True, force=True, queue="keep")

    def queue_step(self, deck: int, step: int) -> None:
        dk = self.engine.decks[deck]
        if not self.autoplay.current(deck):
            self.status_message.emit(f"El deck {'AB'[deck]} no está reproduciendo una playlist "
                                     "(usa «Reproducir» en la pestaña Playlists).")
            return
        if step < 0 and dk.loaded and dk.position_s > 3.0:
            dk.seek(0.0)   # como en cualquier reproductor: «anterior» primero vuelve al inicio
            return
        nxt = self.autoplay.advance(deck, step)
        if not nxt:
            self.status_message.emit("No hay más canciones en la cola.")
            return
        self.load_track(deck, nxt[0], play=True, force=True, queue="keep")

    def toggle_deck(self, deck: int) -> None:
        self.engine.decks[deck].toggle_play()

    def _maybe_preload(self, deck: int) -> None:
        nxt = self.autoplay.peek(deck)
        if not nxt or self._preloading[deck] == nxt or self._preload.get(deck, {}).get("path") == nxt:
            return
        self._preloading[deck] = nxt
        sr = self.engine.sr

        def work():
            try:
                audio = decode(nxt, sr)
                self.loader.preloaded.emit(deck, nxt, sr, audio, self._analyze(audio, sr))
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_preloaded(self, deck: int, path: str, sr: int, audio, extras) -> None:
        if sr == self.engine.sr:
            self._preload[deck] = {"path": path, "sr": sr, "audio": audio, "extras": extras}

    def _queue_tick(self, i: int, dk) -> None:
        """Reproducción continua: detectar el final y pasar a la siguiente."""
        c = self.autoplay.current(i)
        if not c or not dk.loaded or dk.path != c.path:
            return
        repeat_one = self.autoplay.mode_for("repeat_one", c.playlist_id)
        if dk.ended and not self._loading[i] and not self._queue_done[i]:
            if repeat_one:                 # bucle canción: la misma vuelve a empezar
                dk.seek(0.0)
                dk.play()
                return
            nxt = self.autoplay.advance(i)
            if nxt:
                self.load_track(i, nxt[0], play=True, force=True, queue="keep")
            else:
                self._queue_done[i] = True
                self.status_message.emit(f"Deck {'AB'[i]}: terminó la playlist.")
        elif dk.playing and not repeat_one and dk.duration_s - dk.position_s < 25:
            self._maybe_preload(i)

    def _save_cues(self, deck: int) -> None:
        d = self.engine.decks[deck]
        if d.loaded:
            self.store.save_cues(d.path, d.cue_point / d.sr, d.hotcues)
            self._last_cues[deck] = (d.path, round(d.cue_point / d.sr, 3), tuple(d.hotcues))
            self.library.refresh_cue_cell(d.path)

    # ------------------------------------------------------------------ salida de audio
    def _fill_outputs(self) -> None:
        from ..devices import pretty
        show_all = self.all_apis.isChecked()
        self.out_combo.blockSignals(True)
        self.out_combo.clear()
        devices = list_output_devices()
        self._outputs = {d.label: d for d in devices}
        default = default_output_name()
        self.out_combo.addItem("\u27F3 Predeterminada de Windows" + (f"   (ahora: {pretty(default)})" if default else ""), "")
        has_wasapi = any(d.api == "Windows WASAPI" for d in devices)
        for d in devices:
            # Una entrada por salida (WASAPI). Las demás API de Windows (MME, DirectSound, WDM-KS)
            # son la MISMA salida por otra vía: solo se muestran con «Todas las API».
            if has_wasapi and not show_all and d.api != "Windows WASAPI" and d.label != self.engine.device_name:
                continue
            self.out_combo.addItem(d.display(show_api=show_all or not has_wasapi), d.label)
        idx = self.out_combo.findData(self.engine.device_name)
        self.out_combo.setCurrentIndex(max(0, idx))
        self.out_combo.blockSignals(False)
        self._fill_pairs()

    def select_output(self, label: str, offset: int = 0) -> None:
        """Cambiar la salida desde otra pestaña (p. ej. el selector de Playlists)."""
        if label and label not in self._outputs:
            return
        if self.out_combo.findData(label) < 0:
            self.all_apis.setChecked(True)
        self.out_combo.setCurrentIndex(max(0, self.out_combo.findData(label)))
        self._fill_pairs()
        self.pair_combo.setCurrentIndex(max(0, self.pair_combo.findData(offset)))
        self._apply_output()

    def on_system_outputs_changed(self, loopbacks) -> None:
        """El vigilante detectó que se conectó/desconectó una salida o cambió la predeterminada."""
        from ..devices import KIND_LABELS, device_kind, pretty
        names = {d.name.replace(" [Loopback]", "") for d in loopbacks}
        default = next((d.name.replace(" [Loopback]", "") for d in loopbacks if d.is_default), "")
        prev = getattr(self, "_sys_outputs", None)
        self._sys_outputs = (names, default)
        if prev is None:
            return                      # primera lectura al abrir el programa
        prev_names, prev_default = prev
        added, removed = names - prev_names, prev_names - names
        if not added and not removed and default == prev_default:
            return
        self._refresh_outputs(announce=False)      # PortAudio solo ve los cambios si se relee
        msgs = []
        for n in sorted(added):
            msgs.append(f"Nueva salida ({KIND_LABELS[device_kind(n)]}): {pretty(n)}")
        for n in sorted(removed):
            msgs.append(f"Se desconectó: {n}")
        if not self.engine.device_name and default and default != prev_default:
            msgs.append(f"los decks ahora suenan por {pretty(default)}")
        elif added and self.engine.device_name:
            msgs.append("para usarla, elígela en «Salida de audio»")
        if msgs:
            self.status_message.emit(" · ".join(msgs))

    def _fill_pairs(self) -> None:
        dev = self._outputs.get(self.out_combo.currentData() or "")
        channels = dev.channels if dev else 2
        self.pair_combo.clear()
        for off in range(0, max(2, channels) - 1, 2):
            label = f"{off + 1}-{off + 2}"
            if dev and dev.is_dj and channels >= 4:
                label += {0: "  (MASTER)", 2: "  (AUDÍFONOS)"}.get(off, "")
            self.pair_combo.addItem(label, off)
        if (self.out_combo.currentData() or "") == self.engine.device_name:
            self.pair_combo.setCurrentIndex(max(0, self.pair_combo.findData(self.engine.channel_offset)))

    def _apply_output(self) -> None:
        label = self.out_combo.currentData() or ""
        offset = int(self.pair_combo.currentData() or 0)
        if self.engine.set_output(label, offset):
            ps = self.settings.section("player")
            ps["output_device"], ps["output_channel_offset"] = label, offset
            self.settings.save()
            self.status_message.emit(f"Salida de audio: {self.out_combo.currentText()} · canales {offset + 1}-{offset + 2}")
        else:
            self.status_message.emit(self.engine.error + "  — Se mantiene la salida anterior.")
            self._fill_outputs()
        self._update_out_info()

    def _refresh_outputs(self, announce: bool = True) -> None:
        """Relee los dispositivos (PortAudio solo los ve al iniciar) y reabre la salida."""
        self.engine.stop()
        refresh_devices()
        wanted = self.settings.section("player").get("output_device", "")
        if wanted and find_device(wanted) is None:
            # el dispositivo elegido no está (p. ej. controlador desconectado): usar el predeterminado
            self.engine.device_name, self.engine.channel_offset = "", 0
            self.status_message.emit("La salida de audio elegida no está conectada: se usa la predeterminada de Windows.")
        elif wanted:
            self.engine.device_name = wanted
            self.engine.channel_offset = int(self.settings.section("player").get("output_channel_offset", 0))
        self._start_engine()
        self._fill_outputs()
        self._update_out_info()
        dj = [d for d in self._outputs.values() if d.is_dj]
        if announce:
            self.status_message.emit(f"{len(self._outputs)} salidas de audio encontradas.")
        elif dj and not self.engine.device_name:
            self.status_message.emit(f"Se detectó la salida de audio «{dj[0].name}»: elígela en «Salida de audio» y pulsa Aplicar.")

    def _update_out_info(self) -> None:
        from ..devices import pretty
        if self.engine.stream is None:
            self.out_info.setText("\u26A0 sin salida")
            self.output_changed.emit("\u26A0 sin salida de audio")
        else:
            self.out_info.setText(f"{self.engine.sr} Hz · {self.engine.out_channels} canales")
            self.output_changed.emit(pretty(active_output_name(self.engine)))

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
            QTimer.singleShot(1500, lambda: self._refresh_outputs(announce=False))
            for d in (0, 1):
                if self.engine.decks[d].loaded:
                    self.midi.load_animation(d)
        else:
            self.midi_label.setText("Controlador: no conectado")
            self.midi_led.setStyleSheet("color:#5b6372; font-size:14pt;")
            QTimer.singleShot(1500, lambda: self._refresh_outputs(announce=False))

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
            self._browse_target().load_from_controller(deck)
        elif action == "browse_turn":
            self._browse_target().browse_turn(int(value))
        elif action == "browse_press" and pressed:
            self._browse_target().browse_press()
        elif action == "browse_press_shift" and pressed:
            self._browse_target().browse_back()

    def _browse_target(self):
        """La perilla BROWSE navega la lista de la pestaña visible (Reproducción o Playlists)."""
        target = self.browse_provider() if self.browse_provider else None
        return target or self.library

    def _open_learn(self) -> None:
        from .midi_learn import MidiLearnDialog
        dlg = MidiLearnDialog(self.midi, self.settings, self)
        dlg.exec()

    # ------------------------------------------------------------------ refresco + LEDs
    def _show_section(self, name: str, on: bool) -> None:
        box, btn, label = ((self.waves_box, self.waves_toggle, "Ondas") if name == "waves"
                           else (self.decks_box, self.decks_toggle, "Decks y HOT CUEs"))
        box.setVisible(on)
        btn.setText(("\u25BE " if on else "\u25B8 ") + label)
        self.settings.section("player")["show_" + name] = on
        self.mini.setVisible(not self.decks_toggle.isChecked())

    def _update_mini(self) -> None:
        for d, dk in enumerate(self.engine.decks):
            if dk.loaded:
                txt = (f"{'AB'[d]}  {dk.title[:40]}   {fmt_time(dk.position_s)} / "
                       f"-{fmt_time(max(0.0, dk.duration_s - dk.position_s))}")
            else:
                txt = f"{'AB'[d]}  sin pista"
            if self.mini_info[d].text() != txt:
                self.mini_info[d].setText(txt)
            self.mini_play[d].setText("\u275A\u275A" if dk.is_playing else "\u25B6")
            set_lit(self.mini_play[d], dk.is_playing)

    def _tick(self) -> None:
        if self.engine.stream is None and any(d.is_playing for d in self.engine.decks):
            now = time.monotonic()
            if now - getattr(self, "_no_out_warned", 0) > 6:
                self._no_out_warned = now
                self.status_message.emit("\u26A0 No hay salida de audio abierta: elige una en «Salida de audio» "
                                         "y pulsa Aplicar (o \u21BB para buscar de nuevo).")
        if self.mini.isVisible():
            self._update_mini()
        self._blink_count = (self._blink_count + 1) % 16
        self._blink = self._blink_count < 8          # ~2 Hz
        for i, (dk, dw) in enumerate(zip(self.engine.decks, self.deck_widgets)):
            dk.scrub_idle_check()
            self.waves[i].update()
            self._queue_tick(i, dk)
            dw.refresh(self._blink)
            c = self.autoplay.current(i)
            pl = self.store.get(c.playlist_id) if c and dk.loaded and dk.path == c.path else None
            mode = {"repeat_one": "  \u00B7 bucle canción", "repeat": "  \u00B7 bucle lista",
                    "system": "  \u00B7 bucle sistema"}.get(
                self.autoplay.active_mode("mix" if c and c.playlist_id == "__mix__" else "playlist"), "") if pl else ""
            dw.set_queue_text(f"\u266B {pl.name} \u00B7 {c.index + 1}/{len(pl.tracks)}{mode}" if pl else "")
            # guardado automático: si cambió el CUE o algún HOT CUE, guardarlo ya
            if dk.loaded and self._blink_count == 0:
                state = (dk.path, round(dk.cue_point / dk.sr, 3), tuple(dk.hotcues))
                if state != self._last_cues[i]:
                    if self._last_cues[i] is not None and self._last_cues[i][0] == dk.path:
                        self._save_cues(i)
                    self._last_cues[i] = state
            if self.midi.is_connected():
                self.midi.led("play", i, dk.is_playing or (dk.loaded and self._blink))
                self.midi.led("cue", i, dk.loaded and not dk.is_playing and (dk.at_cue() or self._blink))
                for h in range(8):           # solo 1-8 tienen pad (y LED) en el controlador
                    self.midi.led("hotcue", i, dk.loaded and dk.hotcues[h] is not None, index=h)
                self.midi.vu(i, min(1.0, dk.peak) if dk.playing else 0.0)
