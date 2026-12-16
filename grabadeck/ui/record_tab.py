"""Pestaña de grabación del audio del sistema con corte automático por canción."""
from __future__ import annotations

import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QFrame, QScrollArea, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QMessageBox, QPushButton, QSlider, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget, QAbstractItemView)

from ..library.scanner import fmt_time
from ..recording import media_session
from ..recording.capture import (DEFAULT_SOURCE, PLAYER_SOURCE, TEST_SOURCE, FileSimulationBackend,
                                 WasapiLoopbackBackend, list_loopback_devices, resolve_source)
from ..recording.detector import DetectorConfig
from ..recording.exporter import export_audio, safe_filename, unique_path
from ..recording.recorder import Recorder, Segment
from ..settings import Settings
from .theme import set_lit
from ..devices import KIND_LABELS, device_kind, pretty
from . import file_dialogs as fd
from .widgets import ScaledLevelMeter

DEFAULT_GAIN_DB = -12.0

REASONS = {"silencio": "Silencio al final", "silencio largo": "Silencio muy largo", "metadatos": "Cambio de pista",
           "caida": "Transición corta", "fragmento": "Fragmento corto", "manual": "Detenido a mano",
           "sin_audio": "Sin canción detectada", "desconectado": "Dispositivo desconectado",
           "recuperada": "Recuperada tras un cierre"}


class _ExportSignals(QObject):
    done = Signal(object, str, str)   # segment, ruta, error


class RecordTab(QWidget):
    status_message = Signal(str)

    devices_listed = Signal(object)   # lista de CaptureDevice (desde el hilo que la consulta)

    def __init__(self, settings: Settings, open_in_deck: Callable[[int, str], None],
                 player_output: Callable[[], str] = lambda: "", parent=None):
        super().__init__(parent)
        self.player_output = player_output     # nombre de la salida que usa la pestaña Reproducción
        self._devices = []
        self._dev_signature = None
        self._listing = False
        self.settings = settings
        self.rs = settings.section("recording")
        self.open_in_deck = open_in_deck
        self.recorder = Recorder(self)
        self.recorder.levels.connect(self._on_levels)
        self.recorder.status.connect(self._on_status)
        self.recorder.segment_finished.connect(self._on_segment)
        self.recorder.stopped.connect(self._on_stopped)
        self.segments: list[Segment] = []
        self.export_signals = _ExportSignals()
        self.export_signals.done.connect(self._on_exported)

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        left = QVBoxLayout()
        root.addLayout(left, 3)

        # ---- fuente
        src = QHBoxLayout()
        src.addWidget(QLabel("Grabar lo que suena por:"))
        self.device = QComboBox()
        self.device.setMinimumWidth(320)
        self.device.setToolTip("Se graba lo que suena por esta salida de audio.\n"
                               "«Predeterminada» y «La misma que Reproducción» se resuelven al pulsar GRABAR,\n"
                               "así funciona igual con el portátil solo o con el controlador conectado.")
        self.device.currentIndexChanged.connect(self._on_source_changed)
        src.addWidget(self.device, 1)
        src.addWidget(QLabel("Canales:"))
        self.rec_pair = QComboBox()
        self.rec_pair.setToolTip("En los controladores Pioneer: 1-2 = MASTER, 3-4 = AUDÍFONOS")
        self.rec_pair.currentIndexChanged.connect(lambda *_: self._update_source_info())
        src.addWidget(self.rec_pair)
        refresh = QPushButton("↻")
        refresh.setToolTip("Buscar dispositivos de audio de nuevo")
        refresh.clicked.connect(lambda: self._request_devices(force=True))
        src.addWidget(refresh)
        test = QPushButton("\U0001F9EA Probar con archivo…")
        test.setToolTip("Simula una grabación con un archivo de audio para probar la detección del final")
        test.clicked.connect(self.start_test_recording)
        self._test_btn = test
        left.addLayout(src)
        self.source_info = QLabel("")
        self.source_info.setProperty("class", "muted")
        left.addWidget(self.source_info)
        self.devices_listed.connect(self._on_devices_listed)
        # la lista se actualiza sola con el vigilante de dispositivos (ver device_watcher.py)

        # ---- botones grandes
        btns = QHBoxLayout()
        self.rec_btn = QPushButton("●  GRABAR")
        self.rec_btn.setObjectName("recButton")
        self.rec_btn.clicked.connect(self.start_recording)
        self.stop_btn = QPushButton("■  DETENER")
        self.stop_btn.setObjectName("stopButton")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(lambda: self.recorder.stop("manual"))
        self.save_btn = QPushButton("\U0001F4BE  GUARDAR COMO…")
        self.save_btn.setObjectName("saveButton")
        self.save_btn.setToolTip("Guarda la grabación seleccionada (o la última) como WAV o MP3 donde tú elijas")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save_target)
        btns.addWidget(self.rec_btn, 2)
        btns.addWidget(self.stop_btn, 1)
        btns.addWidget(self.save_btn, 2)
        left.addLayout(btns)

        # ---- nivel y ganancia de grabación (como en Audacity)
        lvl = QGroupBox("Nivel de grabación")
        lv = QVBoxLayout(lvl)
        lv.setContentsMargins(8, 4, 8, 6)
        self.meter = ScaledLevelMeter()
        lv.addWidget(self.meter)
        readout = QHBoxLayout()
        self.lbl_peak = QLabel("Pico: L —  R —")
        self.lbl_peak.setStyleSheet("font-family: Consolas, monospace;")
        self.lbl_peak.setToolTip("Nivel de pico actual de cada canal (dBFS)")
        self.lbl_max = QLabel("Máximo: —")
        self.lbl_max.setStyleSheet("font-family: Consolas, monospace;")
        self.lbl_max.setToolTip("El pico más alto desde que empezó la grabación o el monitoreo.\n"
                                "Lo ideal: entre -6 y -1 dBFS, sin llegar a 0.")
        self.clip_btn = QPushButton("CLIP")
        self.clip_btn.setObjectName("clipLed")
        self.clip_btn.setToolTip("Se enciende en rojo si la señal llegó a 0 dBFS (saturación).\nClic para reiniciar.")
        self.clip_btn.clicked.connect(self._reset_peaks)
        readout.addWidget(self.lbl_peak)
        readout.addSpacing(16)
        readout.addWidget(self.lbl_max)
        readout.addStretch(1)
        readout.addWidget(self.clip_btn)
        lv.addLayout(readout)
        gain_row = QHBoxLayout()
        gain_row.addWidget(QLabel("\U0001F39A Ganancia:"))
        self.gain_slider = QSlider(Qt.Horizontal)
        self.gain_slider.setRange(-48, 24)            # pasos de 0,5 dB: -24 … +12 dB
        self.gain_slider.setTickPosition(QSlider.TicksBelow)
        self.gain_slider.setTickInterval(12)
        self.gain_slider.setToolTip("Sube o baja el volumen que se graba (−24 a +12 dB).\n"
                                    "Se aplica en float 32 bits: no degrada la calidad.")
        self.gain_spin = QDoubleSpinBox()
        self.gain_spin.setRange(-24.0, 12.0)
        self.gain_spin.setSingleStep(0.5)
        self.gain_spin.setDecimals(1)
        self.gain_spin.setSuffix(" dB")
        self.gain_slider.valueChanged.connect(lambda v: self.gain_spin.setValue(v / 2))
        self.gain_spin.valueChanged.connect(self._set_gain)
        gain_row.addWidget(self.gain_slider, 1)
        gain_row.addWidget(self.gain_spin)
        zero = QPushButton("\u221212 dB")
        zero.setToolTip("Volver a la ganancia predeterminada (\u221212 dB)")
        zero.clicked.connect(lambda: self.gain_spin.setValue(DEFAULT_GAIN_DB))
        gain_row.addWidget(zero)
        self.suggest_btn = QPushButton("Ajustar al máximo")
        self.suggest_btn.setToolTip("Calcula la ganancia para que el pico más alto medido quede en −1 dBFS")
        self.suggest_btn.clicked.connect(self._suggest_gain)
        tools_row = QHBoxLayout()           # tercera fila: herramientas del nivel
        tools_row.addWidget(self.suggest_btn)
        self.monitor_btn = QPushButton("\U0001F442 Monitorear")
        self.monitor_btn.setCheckable(True)
        self.monitor_btn.setToolTip("Ver el nivel sin grabar, para ajustar la ganancia antes de empezar")
        self.monitor_btn.toggled.connect(self._toggle_monitor)
        tools_row.addWidget(self.monitor_btn)
        tools_row.addStretch(1)
        lv.addLayout(gain_row)
        lv.addLayout(tools_row)
        left.addWidget(lvl)
        self._max_db = -120.0
        self._clipped = False
        self._test_backend = None
        self._rec_source = ""
        self.recorder.clipped.connect(self._on_clip)

        info = QGridLayout()
        self.lbl_state = QLabel("Listo para grabar")
        self.lbl_state.setProperty("class", "title")
        self.lbl_time = QLabel("0:00")
        self.lbl_time.setProperty("class", "big")
        self.lbl_now = QLabel("")
        self.lbl_now.setProperty("class", "muted")
        self.lbl_detail = QLabel("")
        self.lbl_detail.setProperty("class", "muted")
        self.lbl_detail.setWordWrap(True)
        info.addWidget(self.lbl_state, 0, 0)
        info.addWidget(self.lbl_time, 0, 1, 2, 1, alignment=Qt.AlignRight)
        info.addWidget(self.lbl_now, 1, 0)
        info.addWidget(self.lbl_detail, 2, 0, 1, 2)
        left.addLayout(info)

        songs_head = QHBoxLayout()
        songs_head.addWidget(QLabel("CANCIONES GRABADAS"))
        songs_head.addStretch(1)
        songs_head.addWidget(self._test_btn)
        left.addLayout(songs_head)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Canción", "Duración", "Motivo del corte", "Guardar / acciones"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._rename)
        self.table.itemSelectionChanged.connect(self._update_save_button)
        left.addWidget(self.table, 1)
        saved_row = QHBoxLayout()
        self.lbl_saved = QLabel("")
        self.lbl_saved.setProperty("class", "muted")
        saved_row.addWidget(self.lbl_saved, 1)
        self.show_btn = QPushButton("\U0001F4C2 Mostrar en la carpeta")
        self.show_btn.hide()
        self.show_btn.clicked.connect(lambda: self._show_in_folder(self._last_saved))
        saved_row.addWidget(self.show_btn)
        left.addLayout(saved_row)
        self._last_saved = ""

        # ---- ajustes
        right_box = QWidget()
        right = QVBoxLayout(right_box)
        right.setContentsMargins(0, 0, 6, 0)
        right_scroll = QScrollArea()
        right_scroll.setWidget(right_box)
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setMinimumWidth(330)
        root.addWidget(right_scroll, 2)
        g = QGroupBox("Detección automática del final de la canción")
        f = QFormLayout(g)
        self.silence_db = self._dspin(-90, -20, 1, self.rs["silence_db"], " dBFS")
        self.min_silence = self._dspin(0.5, 15, 0.1, self.rs["min_silence_s"], " s")
        self.min_song = self._dspin(0, 600, 5, self.rs["min_song_s"], " s")
        self.max_intent = self._dspin(3, 120, 1, self.rs["max_intentional_silence_s"], " s")
        f.addRow("Umbral de silencio:", self.silence_db)
        f.addRow("Silencio para cortar:", self.min_silence)
        f.addRow("Duración mínima de canción:", self.min_song)
        f.addRow("Silencio intencional máx.:", self.max_intent)
        self.use_meta = QCheckBox("Usar lo que informa Windows (Spotify, navegador…)")
        self.use_meta.setToolTip("Usa el título y el tiempo restante que publica el reproductor (Spotify, YouTube en el navegador…)\npara cortar en cambios de canción y no cortar en silencios intencionales.")
        self.use_meta.setChecked(self.rs["use_metadata"])
        self.tight = QCheckBox("Transiciones sin silencio (experimental)")
        self.tight.setToolTip("Corta cuando el volumen cae de golpe y vuelve, aunque no haya silencio.\nPuede cortar en pausas dramáticas dentro de una canción.")
        self.tight.setChecked(self.rs["tight_transitions"])
        self.chain = QCheckBox("Seguir grabando (un archivo por canción)")
        self.chain.setToolTip("En vez de detenerse al terminar la canción, sigue y guarda cada canción por separado.")
        self.chain.setChecked(self.rs["chain"])
        self.trim = QCheckBox("Recortar silencio al inicio y al final")
        self.trim.setChecked(self.rs["trim_silence"])
        for w in (self.use_meta, self.tight, self.chain, self.trim):
            f.addRow(w)
        avail = media_session.available()
        meta_lbl = QLabel("✔ Metadatos de Windows disponibles" if avail else
                          "⚠ Metadatos de Windows no disponibles: solo se usará el audio")
        meta_lbl.setProperty("class", "muted")
        f.addRow(meta_lbl)
        right.addWidget(g)

        e = QGroupBox("Formato de exportación")
        ef = QFormLayout(e)
        self.wav_sub = QComboBox()
        for key, label in (("FLOAT", "32 bits float (idéntico a la captura)"), ("PCM_24", "24 bits"),
                           ("PCM_16", "16 bits (calidad CD)")):
            self.wav_sub.addItem(label, key)
        self.wav_sub.setCurrentIndex(max(0, self.wav_sub.findData(self.rs["wav_subtype"])))
        self.mp3_br = QComboBox()
        for br in (320, 256, 192):
            self.mp3_br.addItem(f"{br} kbps", br)
        self.mp3_br.setCurrentIndex(max(0, self.mp3_br.findData(self.rs["mp3_bitrate"])))
        ef.addRow("WAV:", self.wav_sub)
        ef.addRow("MP3:", self.mp3_br)
        self.auto_save = QCheckBox("Guardar sin preguntar al terminar")
        self.auto_save.setToolTip("Guarda cada canción en la carpeta y formato de abajo sin preguntar.")
        self.auto_save.setChecked(self.rs["auto_save"])
        self.auto_fmt = QComboBox()
        self.auto_fmt.addItems(["wav", "mp3"])
        self.auto_fmt.setCurrentText(self.rs["auto_save_format"])
        self.auto_dir = QPushButton(self._short(self.rs["auto_save_dir"]))
        self.auto_dir.clicked.connect(self._pick_auto_dir)
        ef.addRow(self.auto_save)
        ef.addRow("Formato automático:", self.auto_fmt)
        ef.addRow("Carpeta:", self.auto_dir)
        right.addWidget(e)
        note = QLabel("WAV = sin pérdida. MP3 siempre comprime (con pérdida), aunque a 320 kbps la diferencia "
                      "es difícil de oír.\nConsejo: deja el volumen de la app reproductora al 100% y usa el "
                      "volumen de Windows/altavoces para escuchar; la captura toma la mezcla del sistema.")
        note.setWordWrap(True)
        note.setProperty("class", "muted")
        right.addWidget(note)
        right.addStretch(1)

        self.gain_spin.setValue(DEFAULT_GAIN_DB)     # siempre empieza en -12 dB (pedido del cliente)
        self._set_gain(self.gain_spin.value())
        self._fill_devices()
        QTimer.singleShot(900, self.recover_sessions)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _dspin(lo, hi, step, value, suffix):
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setDecimals(1)
        s.setValue(float(value))
        s.setSuffix(suffix)
        return s

    @staticmethod
    def _short(path: str) -> str:
        p = Path(path)
        return f"…/{p.parent.name}/{p.name}" if len(str(p)) > 40 else str(p)

    def _pick_auto_dir(self) -> None:
        d = fd.existing_dir(self, "Carpeta para guardar", "recordings", start=self.rs["auto_save_dir"])
        if d:
            self.rs["auto_save_dir"] = d
            self.auto_dir.setText(self._short(d))

    # ------------------------------------------------------------------ fuente (dispositivos)
    def _request_devices(self, force: bool = False) -> None:
        """Consulta los dispositivos en segundo plano (no congela la interfaz)."""
        if self._listing or self.recorder.recording or self.recorder.monitoring:
            return
        from PySide6.QtWidgets import QApplication
        # nunca mientras haya un diálogo o menú abierto (p. ej. «Guardar como»)
        if not force and (QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None
                          or not self.isVisible()):
            return
        self._listing = True
        if force:
            self._dev_signature = None

        def work():
            try:
                devs = list_loopback_devices()
            except Exception:
                devs = []
            self.devices_listed.emit(devs)

        threading.Thread(target=work, daemon=True).start()

    def _fill_devices(self) -> None:
        """Primera carga (síncrona) al abrir la app."""
        try:
            devs = list_loopback_devices()
        except Exception as exc:
            devs = []
            self.status_message.emit(f"No se pudieron listar dispositivos: {exc}")
        self._listing = True
        self._on_devices_listed(devs)

    def _on_devices_listed(self, devs) -> None:
        self._listing = False
        sig = tuple((d.name, d.is_default, d.channels, d.sample_rate) for d in devs) + (self.player_output(),)
        if sig == self._dev_signature:
            return
        first = self._dev_signature is None
        old_names = {d.name for d in self._devices}
        self._dev_signature = sig
        self._devices = devs
        wanted = self.device.currentData() if not first else self.rs.get("device", DEFAULT_SOURCE)
        if wanted in ("", TEST_SOURCE, None):
            wanted = DEFAULT_SOURCE
        default = next((d for d in devs if d.is_default), None)
        player_dev = resolve_source(PLAYER_SOURCE, devs, self.player_output())
        self.device.blockSignals(True)
        self.device.clear()
        self.device.addItem("\u27F3  Salida predeterminada de Windows" +
                            (f"   (ahora: {pretty(default.output_name)})" if default else ""), DEFAULT_SOURCE)
        self.device.addItem("\U0001F517  La misma salida que Reproducción" +
                            (f"   (ahora: {pretty(player_dev.output_name)})" if player_dev else "   (no disponible)"),
                            PLAYER_SOURCE)
        for d in devs:
            self.device.addItem(f"{pretty(d.output_name)}  ·  {d.sample_rate} Hz · {d.channels} canales"
                                + ("  (predeterminada)" if d.is_default else ""), d.name)
        idx = self.device.findData(wanted)
        lost = idx < 0
        self.device.setCurrentIndex(idx if idx >= 0 else 0)
        self.device.blockSignals(False)
        self._on_source_changed()
        if not first:
            new = [d for d in devs if d.name not in old_names]
            if lost:
                self.status_message.emit("La salida elegida para grabar ya no está conectada: "
                                         "se usará la salida predeterminada de Windows.")
            elif new:
                n = new[0].output_name
                extra = ""
                if (self.device.currentData() or DEFAULT_SOURCE) == DEFAULT_SOURCE and new[0].is_default:
                    extra = " · las grabaciones tomarán lo que suene por ahí"
                self.status_message.emit(f"Nueva salida ({KIND_LABELS[device_kind(n)]}): {pretty(n)}{extra}")

    def _current_device(self):
        choice = self.device.currentData() or DEFAULT_SOURCE
        return resolve_source(choice, self._devices, self.player_output())

    def _on_source_changed(self, *_) -> None:
        dev = self._current_device()
        channels = dev.channels if dev else 2
        prev = self.rec_pair.currentData()
        if prev is None:
            prev = int(self.rs.get("channel_offset", 0))
        self.rec_pair.blockSignals(True)
        self.rec_pair.clear()
        for off in range(0, max(2, channels) - 1, 2):
            label = f"{off + 1}-{off + 2}"
            if dev and dev.is_dj and channels >= 4:
                label += {0: "  (MASTER)", 2: "  (AUDÍFONOS)"}.get(off, "")
            self.rec_pair.addItem(label, off)
        self.rec_pair.setCurrentIndex(max(0, self.rec_pair.findData(prev)))
        self.rec_pair.blockSignals(False)
        self.rec_pair.setEnabled(channels > 2)
        self._update_source_info()

    def _update_source_info(self) -> None:
        dev = self._current_device()
        if dev is None:
            if self.device.currentData() == PLAYER_SOURCE:
                txt = ("\u26A0 La salida de Reproducción no tiene captura disponible. "
                       "Elige otra salida o la predeterminada.")
            else:
                txt = "\u26A0 No se encontró ninguna salida de audio para grabar. Pulsa \u21BB."
            self.source_info.setText(txt)
            self.source_info.setStyleSheet("color:#ffd23d;")
            return
        off = int(self.rec_pair.currentData() or 0)
        chans = f"canales {off + 1}-{off + 2}" if dev.channels > 2 else ("estéreo" if dev.channels == 2 else "mono")
        self.source_info.setText(f"Se grabará: {pretty(dev.output_name)}  ·  "
                                 f"{dev.sample_rate} Hz  ·  {chans}  ·  float 32 bits")
        self.source_info.setStyleSheet("")

    def _make_backend(self):
        dev = self._current_device()
        if dev is None:
            raise RuntimeError("No hay una salida de audio disponible para grabar.\n"
                               "Revisa que el dispositivo esté conectado y pulsa \u21BB.")
        return WasapiLoopbackBackend(dev.name, int(self.rec_pair.currentData() or 0))

    def _save_settings(self) -> None:
        rs = self.rs
        rs.update({
            "device": self.device.currentData() or DEFAULT_SOURCE,
            "channel_offset": int(self.rec_pair.currentData() or 0),
            "silence_db": self.silence_db.value(), "min_silence_s": self.min_silence.value(),
            "min_song_s": self.min_song.value(), "max_intentional_silence_s": self.max_intent.value(),
            "use_metadata": self.use_meta.isChecked(), "tight_transitions": self.tight.isChecked(),
            "chain": self.chain.isChecked(), "trim_silence": self.trim.isChecked(),
            "wav_subtype": self.wav_sub.currentData(), "mp3_bitrate": self.mp3_br.currentData(),
            "auto_save": self.auto_save.isChecked(), "auto_save_format": self.auto_fmt.currentText(),
        })
        self.settings.save()

    # ------------------------------------------------------------------ grabar
    def start_test_recording(self) -> None:
        """Grabación simulada desde un archivo (para probar la detección del final)."""
        if self.recorder.recording:
            return
        path = fd.open_file(self, "Archivo para simular la captura")
        if not path:
            return
        speed, ok = QInputDialog.getItem(self, "Velocidad de simulación", "Velocidad:",
                                         ["1x (tiempo real)", "4x", "10x"], 0, False)
        if not ok:
            return
        try:
            self._test_backend = FileSimulationBackend(path, speed=float(speed.split("x")[0]))
        except Exception as exc:
            QMessageBox.critical(self, "Prueba", str(exc))
            return
        self.start_recording()

    def start_recording(self) -> None:
        if self.recorder.recording:
            return
        if self.monitor_btn.isChecked():
            self.monitor_btn.setChecked(False)      # el monitoreo libera el dispositivo
        self._reset_peaks()
        self._save_settings()
        use_meta = self.use_meta.isChecked()
        try:
            backend = self._test_backend if self._test_backend is not None else self._make_backend()
        except Exception as exc:
            QMessageBox.critical(self, "No se pudo iniciar la captura", str(exc))
            return
        if self._test_backend is not None:
            use_meta = False   # los metadatos del sistema no corresponden al archivo de prueba
        self._test_backend = None
        cfg = DetectorConfig(
            silence_db=self.silence_db.value(), min_silence_s=self.min_silence.value(),
            min_song_s=self.min_song.value(), max_intentional_silence_s=self.max_intent.value(),
            use_metadata=use_meta, tight_transitions=self.tight.isChecked())
        self.meter.threshold_db = cfg.silence_db
        try:
            self.recorder.start(backend, cfg, chain=self.chain.isChecked(), trim=self.trim.isChecked())
        except Exception as exc:
            QMessageBox.critical(self, "No se pudo iniciar la captura", str(exc))
            return
        set_lit(self.rec_btn, True)
        self.rec_btn.setText("●  GRABANDO…")
        self.rec_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

        self.device.setEnabled(False)
        self.rec_pair.setEnabled(False)
        self._test_btn.setEnabled(False)
        self.lbl_state.setText("Esperando audio… (dale play a tu música)")
        self._rec_source = getattr(backend, "device_label", "") or "archivo de prueba"
        self.status_message.emit(f"Grabando «{self._rec_source}» a {backend.sample_rate} Hz, "
                                 f"{backend.channels} canales, float 32 bits.")

    def _on_levels(self, l: float, r: float) -> None:
        self.meter.set_levels(l, r)
        fmt = lambda v: "  —  " if v < -99 else f"{v:+5.1f}"
        self.lbl_peak.setText(f"Pico: L {fmt(l)}  R {fmt(r)} dB")
        top = max(l, r)
        if top > self._max_db:
            self._max_db = top
            color = "#ff3b4e" if top >= -0.1 else ("#ffd23d" if top >= -3 else "#e8eaf0")
            self.lbl_max.setText(f"Máximo: {top:+.1f} dB")
            self.lbl_max.setStyleSheet(f"font-family: Consolas, monospace; color:{color};")

    def _on_clip(self, n: int) -> None:
        if not self._clipped:
            self._clipped = True
            set_lit(self.clip_btn, True)
            self.status_message.emit("\u26A0 Saturación: la señal llegó a 0 dBFS. Baja la ganancia.")

    def _reset_peaks(self) -> None:
        self._clipped = False
        set_lit(self.clip_btn, False)
        self._max_db = -120.0
        self.lbl_max.setText("Máximo: —")
        self.lbl_max.setStyleSheet("font-family: Consolas, monospace;")
        self.meter.reset()

    def _set_gain(self, db: float) -> None:
        self.recorder.gain_db = float(db)
        self.rs["gain_db"] = float(db)
        self.gain_slider.blockSignals(True)
        self.gain_slider.setValue(int(round(db * 2)))
        self.gain_slider.blockSignals(False)

    def _suggest_gain(self) -> None:
        if self._max_db < -90:
            self.status_message.emit("Primero reproduce música con «Monitorear» o grabando, para medir el pico.")
            return
        # el máximo medido ya incluye la ganancia actual: calcular cuánto falta para -1 dBFS
        new = max(-24.0, min(12.0, self.gain_spin.value() + (-1.0 - self._max_db)))
        self.gain_spin.setValue(round(new * 2) / 2)
        self._reset_peaks()
        self.status_message.emit(f"Ganancia ajustada a {self.gain_spin.value():+.1f} dB (pico objetivo −1 dBFS).")

    def _toggle_monitor(self, on: bool) -> None:
        if on:
            if self.recorder.recording:
                self.monitor_btn.setChecked(False)
                return
            try:
                self.recorder.start_monitor(self._make_backend())
            except Exception as exc:
                self.status_message.emit(f"No se pudo monitorear: {exc}")
                self.monitor_btn.setChecked(False)
                return
            self._reset_peaks()
            self.lbl_state.setText("Monitoreando el nivel (no se está grabando)")
        else:
            self.recorder.stop_monitor()
            self.meter.reset()
            if not self.recorder.recording:
                self.lbl_state.setText("Listo para grabar")

    def _on_status(self, st: dict) -> None:
        self.lbl_time.setText(fmt_time(st["recorded_s"]))
        self.meter.threshold_db = st["threshold_db"]
        state = st["state"]
        if state == "esperando":
            self.lbl_state.setText("Esperando audio… (dale play a tu música)")
        elif state == "cancion":
            if st["silence_s"] > 0.3:
                self.lbl_state.setText(f"Silencio detectado: {st['silence_s']:.1f} s / {self.min_silence.value():.1f} s")
            else:
                self.lbl_state.setText(f"Grabando canción · {fmt_time(st['song_elapsed_s'])}")
        else:
            self.lbl_state.setText("Entre canciones: esperando la siguiente…")
        now = st.get("now_playing") or ""
        self.lbl_now.setText(f"♫ {now}" if now else "")
        parts = [f"Nivel {st['level_db']:.0f} dBFS (umbral {st['threshold_db']:.0f})"]
        if st.get("remaining_s") is not None:
            parts.append(f"el reproductor indica que quedan {fmt_time(st['remaining_s'])}")
        if st.get("last_reason"):
            parts.append(st["last_reason"])
        if state == "esperando" and st["recorded_s"] > 8 and st["level_db"] < -90:
            self.lbl_detail.setText(f"\u26A0 No llega audio por «{self._rec_source}». ¿La música suena por esa "
                                    "salida? Si no, detén y elige otra en «Grabar lo que suena por».")
            self.lbl_detail.setStyleSheet("color:#ffd23d;")
            return
        self.lbl_detail.setStyleSheet("")
        self.lbl_detail.setText(" · ".join(parts))

    def _persist(self, session=None) -> None:
        """Anota en disco las grabaciones de la(s) sesión(es) para poder recuperarlas."""
        sessions = [session] if session else {s.session.raw_path: s.session for s in self.segments}.values()
        for ses in sessions:
            ses.write_meta(self.segments, recording=self.recorder.recording and ses is self.recorder.session)

    def _on_segment(self, seg: Segment) -> None:
        self.segments.append(seg)
        self._persist(seg.session)
        self._add_row(seg)
        self._update_save_button()
        if seg.reason == "sin_audio":
            label = ("No se detectó ninguna canción (silencio o nivel muy bajo). La grabación quedó en la "
                     "lista por si quieres guardarla o descartarla.")
        elif seg.reason == "desconectado":
            label = "El dispositivo se desconectó: lo grabado hasta ese momento quedó en la lista."
        else:
            label = "Fragmento corto guardado aparte" if seg.fragment else f"Canción terminada: {seg.display_name()}"
        self.status_message.emit(label)
        if self.auto_save.isChecked() and not seg.fragment:
            fmt = self.auto_fmt.currentText()
            path = unique_path(self.rs["auto_save_dir"], safe_filename(seg.display_name()), fmt)
            self._export(seg, path, fmt)

    def _on_stopped(self, reason: str) -> None:
        set_lit(self.rec_btn, False)
        self.rec_btn.setText("●  GRABAR")
        self.rec_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.device.setEnabled(True)
        self._test_btn.setEnabled(True)
        self._on_source_changed()
        self.meter.reset()
        if reason == "auto":
            self.lbl_state.setText("✔ Fin de canción detectado: grabación detenida")
            if not self.auto_save.isChecked():
                self.status_message.emit("La canción terminó. Pulsa «GUARDAR COMO…» para elegir dónde y en qué formato guardarla.")
        elif reason.startswith("error") and "dejó de responder" in reason:
            self.lbl_state.setText("\u26A0 El dispositivo de audio se desconectó")
            self._request_devices(force=True)
            QMessageBox.warning(self, "Dispositivo desconectado",
                                "La salida de audio dejó de responder (¿se desconectó el controlador?).\n"
                                "Lo grabado hasta ese momento quedó en la lista.\n\n"
                                "Revisa «Grabar lo que suena por» y vuelve a pulsar GRABAR.")
        elif reason.startswith("error"):
            self.lbl_state.setText("Error en la captura")
            QMessageBox.critical(self, "Error de captura", reason)
        else:
            self.lbl_state.setText("Grabación detenida")
        if self.table.rowCount():
            self.table.selectRow(self.table.rowCount() - 1)
        self._update_save_button()

    # ------------------------------------------------------------------ tabla
    def _row_of(self, seg: Segment) -> int:
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).data(Qt.UserRole) == seg.id:
                return r
        return -1

    def _add_row(self, seg: Segment) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        name = QTableWidgetItem(seg.display_name() + ("  (fragmento)" if seg.fragment else ""))
        name.setData(Qt.UserRole, seg.id)
        name.setToolTip("Doble clic para renombrar")
        self.table.setItem(r, 0, name)
        self.table.setItem(r, 1, QTableWidgetItem(fmt_time(seg.duration_s)))
        self.table.setItem(r, 2, QTableWidgetItem(REASONS.get(seg.reason, seg.reason)))
        cell = QWidget()
        lay = QHBoxLayout(cell)
        lay.setContentsMargins(2, 2, 2, 2)
        for text, tip, fn in (
                ("\U0001F4BE Guardar como…", "Elegir carpeta, nombre y formato (WAV o MP3)", lambda *_, s=seg: self.save_as(s)),
                ("\U0001F4C2", "Mostrar el archivo guardado en el Explorador", lambda *_, s=seg: self._show_in_folder(s.exported[-1] if s.exported else "")),
                ("▶ Deck A", "Escuchar en el deck A", lambda *_, s=seg: self._preview(s)),
                ("✕", "Descartar esta grabación", lambda *_, s=seg: self._remove(s))):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            if text == "\U0001F4C2":
                b.setEnabled(False)
                b.setObjectName(f"folder-{seg.id}")
            lay.addWidget(b)
        self.table.setCellWidget(r, 3, cell)
        self.table.resizeRowsToContents()

    def _rename(self, row: int, col: int) -> None:
        seg_id = self.table.item(row, 0).data(Qt.UserRole)
        seg = next((s for s in self.segments if s.id == seg_id), None)
        if not seg:
            return
        text, ok = QInputDialog.getText(self, "Nombre", "Artista - Título:", text=seg.display_name())
        if ok and text.strip():
            if " - " in text:
                seg.artist, seg.title = [t.strip() for t in text.split(" - ", 1)]
            else:
                seg.artist, seg.title = "", text.strip()
            self.table.item(row, 0).setText(seg.display_name())

    FILTERS = {"wav": "WAV sin pérdida (*.wav)", "mp3": "MP3 comprimido (*.mp3)"}

    def _target_segment(self) -> Optional[Segment]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        row = rows[0] if rows else self.table.rowCount() - 1
        if row < 0:
            return None
        seg_id = self.table.item(row, 0).data(Qt.UserRole)
        return next((s for s in self.segments if s.id == seg_id), None)

    def _update_save_button(self) -> None:
        seg = self._target_segment()
        self.save_btn.setEnabled(seg is not None)
        # brilla mientras haya una grabación terminada sin guardar
        set_lit(self.save_btn, seg is not None and not seg.exported)

    def _save_target(self) -> None:
        seg = self._target_segment()
        if seg:
            self.save_as(seg)

    def save_as(self, seg: Segment, fmt: Optional[str] = None) -> None:
        """Diálogo «Guardar como»: el usuario elige carpeta, nombre y formato (WAV o MP3)."""
        fmt = fmt or "mp3"            # MP3 por defecto; WAV queda como segunda opción
        if not fd._dirs().get("recordings") and self.rs.get("last_export_dir"):
            fd.remember("recordings", self.rs["last_export_dir"])
        order = [fmt] + [f for f in ("mp3", "wav") if f != fmt]
        path, chosen = fd.save_file(self, "Guardar grabación como…", "recordings",
                                    f"{safe_filename(seg.display_name())}.{fmt}",
                                    [self.FILTERS[f] for f in order], self.FILTERS[fmt])
        if not path:
            return
        ext = Path(path).suffix.lower().lstrip(".")
        if ext not in ("wav", "mp3"):
            ext = "wav" if chosen == self.FILTERS["wav"] else "mp3"
            path = str(Path(path).with_suffix(f".{ext}"))
        self.rs["last_export_dir"] = str(Path(path).parent)
        self.rs["last_save_format"] = ext
        self._export(seg, path, ext)

    def _export(self, seg: Segment, path, fmt: str) -> None:
        self.status_message.emit(f"Exportando {Path(path).name}…")
        wav_sub, br = self.wav_sub.currentData(), self.mp3_br.currentData()

        def work():
            try:
                out = export_audio(path, seg.read(), seg.session.sample_rate, fmt, wav_sub, br, seg.title, seg.artist)
                self.export_signals.done.emit(seg, str(out), "")
            except Exception as exc:
                self.export_signals.done.emit(seg, str(path), str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_exported(self, seg: Segment, path: str, error: str) -> None:
        if error:
            QMessageBox.critical(self, "Error al exportar", error)
            return
        seg.exported.append(path)
        self._persist(seg.session)
        r = self._row_of(seg)
        if r >= 0:
            self.table.item(r, 0).setText(seg.display_name() + "  ✔")
            self.table.item(r, 0).setToolTip("Guardado en:\n" + "\n".join(seg.exported))
            btn = self.table.cellWidget(r, 3).findChild(QPushButton, f"folder-{seg.id}")
            if btn:
                btn.setEnabled(True)
        self._last_saved = path
        self.lbl_saved.setText(f"✔ Guardado en: {path}")
        self.show_btn.show()
        self._update_save_button()
        self.status_message.emit(f"Guardado: {path}")

    @staticmethod
    def _show_in_folder(path: str) -> None:
        if not path:
            return
        import subprocess
        import sys
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(Path(path))])
        else:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    def _preview(self, seg: Segment) -> None:
        tmp = Path(tempfile.gettempdir()) / f"grabadeck-preview-{seg.id}.wav"
        try:
            export_audio(tmp, seg.read(), seg.session.sample_rate, "wav", "FLOAT")
        except Exception as exc:
            QMessageBox.critical(self, "Vista previa", str(exc))
            return
        self.open_in_deck(0, str(tmp))

    def _remove(self, seg: Segment) -> None:
        if not seg.exported and QMessageBox.question(self, "Eliminar", "Esta grabación no se ha guardado. ¿Eliminarla?") != QMessageBox.Yes:
            return
        r = self._row_of(seg)
        if r >= 0:
            self.table.removeRow(r)
        self.segments = [s for s in self.segments if s.id != seg.id]
        seg.session.write_meta(self.segments)
        self._update_save_button()

    def recover_sessions(self) -> None:
        """Si el programa se cerró de golpe, ofrece recuperar las grabaciones sin guardar."""
        from ..recording.recorder import find_recoverable_sessions
        try:
            found = find_recoverable_sessions({s.raw_path for s in self.recorder.sessions})
        except Exception as exc:
            print("[recuperación]", exc)
            return
        if not found:
            return
        n = sum(len(segs) for _, segs in found)
        ans = QMessageBox.question(
            self, "Recuperar grabaciones",
            f"El programa se cerró la vez anterior sin que se guardaran {n} grabación(es).\n\n"
            "¿Quieres recuperarlas? Aparecerán en «Canciones grabadas» para guardarlas como WAV o MP3.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        for session, segs in found:
            if ans != QMessageBox.Yes:
                session.delete()
                continue
            self.recorder.sessions.append(session)    # se limpiará al cerrar normalmente
            for g in segs:
                seg = Segment(session, int(g["start"]), int(g["end"]), g.get("title", ""), g.get("artist", ""),
                              "recuperada", bool(g.get("fragment", False)))
                self.segments.append(seg)
                self._add_row(seg)
            self._persist(session)
        if ans == QMessageBox.Yes:
            self._update_save_button()
            self.status_message.emit(f"{n} grabación(es) recuperada(s). Guárdalas con «GUARDAR COMO…».")

    def unsaved_count(self) -> int:
        return sum(1 for s in self.segments if not s.exported and not s.fragment)

    def shutdown(self) -> None:
        self.recorder.stop_monitor()
        if self.recorder.recording:
            self.recorder.stop("manual")
            if self.recorder._thread:
                self.recorder._thread.join(timeout=3)
        self._save_settings()
        self.recorder.cleanup_sessions()
