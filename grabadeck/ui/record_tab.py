"""Pestaña de grabación del audio del sistema con corte automático por canción."""
from __future__ import annotations

import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QMessageBox, QPushButton, QSlider, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget, QAbstractItemView)

from ..library.scanner import fmt_time
from ..recording import media_session
from ..recording.capture import (TEST_SOURCE, FileSimulationBackend, WasapiLoopbackBackend,
                                 list_loopback_devices)
from ..recording.detector import DetectorConfig
from ..recording.exporter import export_audio, safe_filename, unique_path
from ..recording.recorder import Recorder, Segment
from ..settings import Settings
from .theme import set_lit
from .widgets import ScaledLevelMeter

REASONS = {"silencio": "Silencio al final", "silencio largo": "Silencio muy largo", "metadatos": "Cambio de pista",
           "caida": "Transición corta", "fragmento": "Fragmento corto", "manual": "Detenido a mano"}


class _ExportSignals(QObject):
    done = Signal(object, str, str)   # segment, ruta, error


class RecordTab(QWidget):
    status_message = Signal(str)

    def __init__(self, settings: Settings, open_in_deck: Callable[[int, str], None], parent=None):
        super().__init__(parent)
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
        src.addWidget(QLabel("Fuente (audio del sistema):"))
        self.device = QComboBox()
        self.device.setMinimumWidth(320)
        src.addWidget(self.device, 1)
        refresh = QPushButton("↻")
        refresh.setToolTip("Actualizar dispositivos")
        refresh.clicked.connect(self._fill_devices)
        src.addWidget(refresh)
        left.addLayout(src)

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
        zero = QPushButton("0 dB")
        zero.setToolTip("Sin cambio de volumen")
        zero.clicked.connect(lambda: self.gain_spin.setValue(0.0))
        gain_row.addWidget(zero)
        self.suggest_btn = QPushButton("Ajustar al máximo")
        self.suggest_btn.setToolTip("Calcula la ganancia para que el pico más alto medido quede en −1 dBFS")
        self.suggest_btn.clicked.connect(self._suggest_gain)
        gain_row.addWidget(self.suggest_btn)
        self.monitor_btn = QPushButton("\U0001F442 Monitorear")
        self.monitor_btn.setCheckable(True)
        self.monitor_btn.setToolTip("Ver el nivel sin grabar, para ajustar la ganancia antes de empezar")
        self.monitor_btn.toggled.connect(self._toggle_monitor)
        gain_row.addWidget(self.monitor_btn)
        lv.addLayout(gain_row)
        left.addWidget(lvl)
        self._max_db = -120.0
        self._clipped = False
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

        left.addWidget(QLabel("CANCIONES GRABADAS"))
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
        right = QVBoxLayout()
        root.addLayout(right, 2)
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
        self.use_meta = QCheckBox("Usar lo que informa Windows (título y tiempo de Spotify, navegador…)")
        self.use_meta.setChecked(self.rs["use_metadata"])
        self.tight = QCheckBox("Detectar transiciones casi sin silencio (experimental)")
        self.tight.setChecked(self.rs["tight_transitions"])
        self.chain = QCheckBox("Seguir grabando: cada canción en un archivo distinto")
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
        self.auto_save = QCheckBox("Guardar automáticamente al terminar cada canción")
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

        self.gain_spin.setValue(float(self.rs.get("gain_db", 0.0)))
        self._set_gain(self.gain_spin.value())
        self._fill_devices()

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
        d = QFileDialog.getExistingDirectory(self, "Carpeta para guardar", self.rs["auto_save_dir"])
        if d:
            self.rs["auto_save_dir"] = d
            self.auto_dir.setText(self._short(d))

    def _fill_devices(self) -> None:
        self.device.clear()
        try:
            devs = list_loopback_devices()
        except Exception as exc:
            devs = []
            self.status_message.emit(f"No se pudieron listar dispositivos: {exc}")
        for d in devs:
            label = f"{d.name}  ·  {d.sample_rate} Hz, {d.channels} canales" + ("  (predeterminado)" if d.is_default else "")
            self.device.addItem(label, d.name)
        self.device.addItem(TEST_SOURCE, TEST_SOURCE)
        saved = self.rs.get("device", "")
        idx = self.device.findData(saved) if saved else 0
        self.device.setCurrentIndex(max(0, idx))

    def _save_settings(self) -> None:
        rs = self.rs
        rs.update({
            "device": self.device.currentData() or "",
            "silence_db": self.silence_db.value(), "min_silence_s": self.min_silence.value(),
            "min_song_s": self.min_song.value(), "max_intentional_silence_s": self.max_intent.value(),
            "use_metadata": self.use_meta.isChecked(), "tight_transitions": self.tight.isChecked(),
            "chain": self.chain.isChecked(), "trim_silence": self.trim.isChecked(),
            "wav_subtype": self.wav_sub.currentData(), "mp3_bitrate": self.mp3_br.currentData(),
            "auto_save": self.auto_save.isChecked(), "auto_save_format": self.auto_fmt.currentText(),
        })
        self.settings.save()

    # ------------------------------------------------------------------ grabar
    def start_recording(self) -> None:
        if self.recorder.recording:
            return
        if self.monitor_btn.isChecked():
            self.monitor_btn.setChecked(False)      # el monitoreo libera el dispositivo
        self._reset_peaks()
        self._save_settings()
        name = self.device.currentData()
        use_meta = self.use_meta.isChecked()
        try:
            if name == TEST_SOURCE:
                path, _ = QFileDialog.getOpenFileName(self, "Archivo para simular la captura", "",
                                                      "Audio (*.wav *.flac *.mp3 *.ogg *.aiff)")
                if not path:
                    return
                speed, ok = QInputDialog.getItem(self, "Velocidad de simulación", "Velocidad:",
                                                 ["1x (tiempo real)", "4x", "10x"], 0, False)
                if not ok:
                    return
                backend = FileSimulationBackend(path, speed=float(speed.split("x")[0]))
                use_meta = False   # los metadatos del sistema no corresponden al archivo
            else:
                backend = WasapiLoopbackBackend(name or "")
        except Exception as exc:
            QMessageBox.critical(self, "No se pudo iniciar la captura", str(exc))
            return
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
        self.lbl_state.setText("Esperando audio… (dale play a tu música)")
        self.status_message.emit(f"Grabando a {backend.sample_rate} Hz, {backend.channels} canales, float 32 bits.")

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
            name = self.device.currentData()
            if name == TEST_SOURCE:
                self.status_message.emit("El monitoreo usa el audio del sistema: elige un dispositivo real.")
                self.monitor_btn.setChecked(False)
                return
            try:
                self.recorder.start_monitor(WasapiLoopbackBackend(name or ""))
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
        self.lbl_detail.setText(" · ".join(parts))

    def _on_segment(self, seg: Segment) -> None:
        self.segments.append(seg)
        self._add_row(seg)
        self._update_save_button()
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
        self.meter.reset()
        if reason == "auto":
            self.lbl_state.setText("✔ Fin de canción detectado: grabación detenida")
            if not self.auto_save.isChecked():
                self.status_message.emit("La canción terminó. Pulsa «GUARDAR COMO…» para elegir dónde y en qué formato guardarla.")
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
        fmt = fmt or self.rs.get("last_save_format", "wav")
        start_dir = self.rs.get("last_export_dir") or str(Path.home())
        suggested = str(Path(start_dir) / f"{safe_filename(seg.display_name())}.{fmt}")
        order = [fmt] + [f for f in ("wav", "mp3") if f != fmt]
        path, chosen = QFileDialog.getSaveFileName(
            self, "Guardar grabación como…", suggested, ";;".join(self.FILTERS[f] for f in order), self.FILTERS[fmt])
        if not path:
            return
        ext = Path(path).suffix.lower().lstrip(".")
        if ext not in ("wav", "mp3"):
            ext = "mp3" if chosen == self.FILTERS["mp3"] else "wav"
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
        self._update_save_button()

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
