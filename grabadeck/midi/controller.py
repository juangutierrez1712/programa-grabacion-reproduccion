"""Comunicación MIDI con el controlador (entrada de botones/perillas y salida a LEDs).

Usa ``mido`` con el backend ``python-rtmidi``. En Windows un puerto MIDI solo
puede abrirlo UNA aplicación a la vez: cierra rekordbox/Serato antes de usarlo.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, Signal

from .mapping import Binding, Mapping

try:
    import mido
except Exception:  # pragma: no cover
    mido = None


def list_input_ports() -> list[str]:
    if mido is None:
        return []
    try:
        return list(mido.get_input_names())
    except Exception:
        return []


def list_output_ports() -> list[str]:
    if mido is None:
        return []
    try:
        return list(mido.get_output_names())
    except Exception:
        return []


class MidiController(QObject):
    # acción, deck, índice, valor  (botones: 1.0 pulsado / 0.0 soltado; relativos: delta; absolutos: 0..1)
    action = Signal(str, int, int, float, str)
    raw_message = Signal(int, int, int)     # para MIDI Learn / monitor
    connection_changed = Signal(str)        # nombre del puerto o "" si desconectado

    def __init__(self, mapping: Mapping, parent=None):
        super().__init__(parent)
        self.mapping = mapping
        self.inport = None
        self.outport = None
        self.port_name = ""
        self._msb: dict[tuple[int, int], int] = {}
        self._sent: dict[tuple[int, int], int] = {}
        self.learning = False

    # ------------------------------------------------------------------ conexión
    def find_port(self, preferred: str = "") -> str:
        ports = list_input_ports()
        if preferred and preferred in ports:
            return preferred
        for p in ports:
            if self.mapping.matches_port(p):
                return p
        for p in ports:
            if "ddj" in p.lower() or "pioneer" in p.lower():
                return p
        return ""

    def open(self, port_name: str) -> bool:
        self.close()
        if mido is None or not port_name:
            return False
        try:
            self.inport = mido.open_input(port_name, callback=self._on_message)
        except Exception as exc:
            print("[midi] no se pudo abrir la entrada:", exc)
            return False
        out_name = self._matching_output(port_name)
        if out_name:
            try:
                self.outport = mido.open_output(out_name)
            except Exception as exc:
                print("[midi] no se pudo abrir la salida (LEDs):", exc)
        self.port_name = port_name
        self._sent.clear()
        self.connection_changed.emit(port_name)
        return True

    @staticmethod
    def _matching_output(in_name: str) -> str:
        outs = list_output_ports()
        if in_name in outs:
            return in_name
        base = in_name.rsplit(" ", 1)[0] if in_name[-1:].isdigit() else in_name
        for o in outs:
            if o.startswith(base) or base.startswith(o.rsplit(" ", 1)[0]):
                return o
        return ""

    def close(self) -> None:
        if self.outport is not None:
            self.all_leds_off()
        for p in (self.inport, self.outport):
            try:
                if p is not None:
                    p.close()
            except Exception:
                pass
        was = bool(self.port_name)
        self.inport = self.outport = None
        self.port_name = ""
        if was:
            self.connection_changed.emit("")

    def is_connected(self) -> bool:
        return self.inport is not None

    def still_present(self) -> bool:
        return not self.port_name or self.port_name in list_input_ports()

    # ------------------------------------------------------------------ entrada (hilo de rtmidi)
    def _on_message(self, msg) -> None:
        data = msg.bytes()
        if len(data) < 3:
            return
        status, d1, d2 = data[0], data[1], data[2]
        if status & 0xF0 == 0x80:          # note-off => note-on con velocidad 0
            status, d2 = 0x90 | (status & 0x0F), 0
        self.raw_message.emit(status, d1, d2)
        if self.learning:
            return
        key = (status, d1)
        b: Optional[Binding] = self.mapping.by_msg.get(key)
        if b is not None:
            self._dispatch(b, d2, is_lsb=False)
            return
        b = self.mapping.lsb_of.get(key)
        if b is not None:
            self._dispatch(b, d2, is_lsb=True)

    def _dispatch(self, b: Binding, value: int, is_lsb: bool) -> None:
        if b.type == "button":
            v = 1.0 if value > 0 else 0.0
        elif b.type == "relative64":
            v = float(value - 64)
        elif b.type == "relative2c":
            v = float(value if value < 64 else value - 128)
        elif b.type == "abs7":
            v = value / 127.0
        elif b.type == "abs14":
            if not is_lsb:
                self._msb[(b.status, b.data1)] = value
                v = (value << 7) / 16383.0
            else:
                msb = self._msb.get((b.status, b.data1), 0)
                v = ((msb << 7) | value) / 16383.0
        else:
            return
        self.action.emit(b.action, b.deck, b.index, v, b.mode)

    # ------------------------------------------------------------------ salida (LEDs)
    def send(self, status: int, d1: int, d2: int, force: bool = False) -> None:
        if self.outport is None:
            return
        key = (status, d1)
        if not force and self._sent.get(key) == d2:
            return
        self._sent[key] = d2
        try:
            self.outport.send(mido.Message.from_bytes([status, d1 & 0x7F, d2 & 0x7F]))
        except Exception:
            pass

    def led(self, name: str, deck: int, on: bool, index: int = 0) -> None:
        for o in self.mapping.outputs.get(name, []):
            if o.deck == deck:
                self.send(o.status, o.data1 + index, 0x7F if on else 0x00)

    def vu(self, deck: int, level: float) -> None:
        for o in self.mapping.outputs.get("vu", []):
            if o.deck == deck:
                self.send(o.status, o.data1, int(max(0.0, min(1.0, level)) * 127))

    def load_animation(self, deck: int) -> None:
        for o in self.mapping.outputs.get("load_anim", []):
            if o.deck == deck:
                self.send(o.status, o.data1, 0x7F, force=True)

    def all_leds_off(self) -> None:
        for name, outs in self.mapping.outputs.items():
            for o in outs:
                if name == "load_anim":
                    continue
                count = 8 if name == "hotcue" else 1
                for i in range(count):
                    self.send(o.status, o.data1 + i, 0, force=True)
