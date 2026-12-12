"""Diálogo MIDI Learn: asigna cualquier botón/perilla del controlador a una acción.

Sirve para controladores distintos al DDJ-FLX4/DDJ-400 o para corregir un mapeo.
También muestra un monitor de mensajes MIDI crudos (útil para diagnosticar).
"""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
                               QPushButton, QSpinBox, QVBoxLayout)

from ..midi.controller import MidiController
from ..midi.mapping import ACTIONS, Mapping
from ..settings import Settings

CC_TYPES = [("abs7", "Absoluto (fader/perilla 0-127)"), ("relative64", "Relativo, centro 64 (jog)"),
            ("relative2c", "Relativo complemento a 2 (encoder/BROWSE)"), ("abs14", "Absoluto 14 bits (MSB + LSB)")]


class MidiLearnDialog(QDialog):
    def __init__(self, midi: MidiController, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MIDI Learn / Monitor")
        self.resize(620, 480)
        self.midi = midi
        self.settings = settings
        self._waiting = False
        self._first: tuple[int, int] | None = None

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Mapeo actual: <b>{midi.mapping.name}</b>. Elige la acción, pulsa «Aprender» "
                             "y mueve/pulsa el control en tu controlador."))
        row = QHBoxLayout()
        self.action = QComboBox()
        for key, label in ACTIONS.items():
            self.action.addItem(label, key)
        row.addWidget(self.action, 2)
        row.addWidget(QLabel("Deck"))
        self.deck = QComboBox()
        self.deck.addItems(["A", "B"])
        row.addWidget(self.deck)
        row.addWidget(QLabel("Pad"))
        self.index = QSpinBox()
        self.index.setRange(1, 8)
        row.addWidget(self.index)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Tipo si es perilla/fader:"))
        self.cc_type = QComboBox()
        for key, label in CC_TYPES:
            self.cc_type.addItem(label, key)
        row2.addWidget(self.cc_type, 1)
        self.jog_mode = QComboBox()
        self.jog_mode.addItems(["bend", "scratch", "search"])
        row2.addWidget(QLabel("Modo jog:"))
        row2.addWidget(self.jog_mode)
        lay.addLayout(row2)
        self.learn_btn = QPushButton("Aprender")
        self.learn_btn.clicked.connect(self._start)
        lay.addWidget(self.learn_btn)
        self.info = QLabel("")
        lay.addWidget(self.info)
        lay.addWidget(QLabel("Monitor MIDI (estado, dato1, dato2):"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(400)
        lay.addWidget(self.log, 1)
        bottom = QHBoxLayout()
        save = QPushButton("Guardar como mapeo personal")
        save.clicked.connect(self._save)
        close = QPushButton("Cerrar")
        close.clicked.connect(self.accept)
        bottom.addStretch(1)
        bottom.addWidget(save)
        bottom.addWidget(close)
        lay.addLayout(bottom)
        midi.raw_message.connect(self._on_raw)

    def _start(self) -> None:
        if not self.midi.is_connected():
            QMessageBox.warning(self, "MIDI", "Primero conecta el controlador.")
            return
        self._waiting = True
        self._first = None
        self.midi.learning = True
        self.info.setText("Esperando un mensaje del controlador…")

    def _on_raw(self, status: int, d1: int, d2: int) -> None:
        self.log.appendPlainText(f"0x{status:02X}  0x{d1:02X}  {d2:3d}")
        if not self._waiting:
            return
        kind = status & 0xF0
        if kind == 0xB0 and self.cc_type.currentData() == "abs14" and self._first is None:
            self._first = (status, d1)   # esperar el LSB
            self.info.setText("MSB recibido; mueve un poco más para captar el LSB…")
            return
        if self._first and (status, d1) == self._first:
            return
        action = self.action.currentData()
        entry = {"action": action, "status": f"0x{status:02X}", "data1": f"0x{d1:02X}",
                 "type": "button" if kind == 0x90 else self.cc_type.currentData()}
        if action not in ("browse_turn", "browse_press", "browse_press_shift", "crossfader"):
            entry["deck"] = self.deck.currentIndex()
        if action in ("hotcue", "hotcue_clear"):
            entry["index"] = self.index.value() - 1
        if action == "jog":
            entry["mode"] = self.jog_mode.currentText()
        if entry["type"] == "abs14" and self._first:
            entry["status"], entry["data1"] = f"0x{self._first[0]:02X}", f"0x{self._first[1]:02X}"
            entry["lsb"] = f"0x{d1:02X}"
        self.midi.mapping.set_binding(entry)
        self._waiting = False
        self.midi.learning = False
        self.info.setText(f"Asignado: {self.action.currentText()} ← {entry['status']} {entry['data1']}")

    def _save(self) -> None:
        self.midi.mapping.raw["name"] = self.midi.mapping.raw.get("name", "Mapeo") + " (personal)" \
            if "(personal)" not in self.midi.mapping.raw.get("name", "") else self.midi.mapping.raw["name"]
        path = self.midi.mapping.save_user_copy("mapeo_personal.json")
        self.midi.mapping = Mapping(self.midi.mapping.raw)
        self.settings.section("midi")["mapping"] = "mapeo_personal.json"
        self.settings.save()
        self.info.setText(f"Guardado en {path}")

    def done(self, r):
        self.midi.learning = False
        try:
            self.midi.raw_message.disconnect(self._on_raw)
        except Exception:
            pass
        super().done(r)
