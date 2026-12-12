"""Mapeo MIDI configurable (JSON) -> acciones de la aplicación."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..paths import data_dir, resource_path

# Acciones que la aplicación entiende (también se usan en el diálogo "MIDI Learn").
ACTIONS = {
    "play": "PLAY/PAUSA", "cue": "CUE", "shift": "SHIFT", "jog_touch": "Jog (tocar)",
    "jog": "Jog (girar)", "tempo": "Tempo", "volume": "Volumen de canal", "load": "LOAD (cargar)",
    "hotcue": "HOT CUE", "hotcue_clear": "Borrar HOT CUE", "browse_turn": "Perilla BROWSE (girar)",
    "browse_press": "Perilla BROWSE (pulsar)", "browse_press_shift": "BROWSE con SHIFT (volver)",
    "crossfader": "Crossfader",
}


def _int(v) -> int:
    return int(v, 16) if isinstance(v, str) else int(v)


@dataclass
class Binding:
    action: str
    type: str                 # button | relative64 | relative2c | abs7 | abs14
    status: int
    data1: int
    deck: int = 0
    index: int = 0
    mode: str = ""
    lsb: Optional[int] = None


@dataclass
class Output:
    deck: int
    status: int
    data1: int
    kind: str = "note"


class Mapping:
    def __init__(self, data: dict):
        self.name = data.get("name", "Mapeo")
        self.port_match = [s.lower() for s in data.get("port_match", [])]
        self.raw = data
        self.by_msg: dict[tuple[int, int], Binding] = {}
        self.lsb_of: dict[tuple[int, int], Binding] = {}
        for item in data.get("inputs", []):
            b = Binding(action=item["action"], type=item.get("type", "button"),
                        status=_int(item["status"]), data1=_int(item["data1"]),
                        deck=int(item.get("deck", 0)), index=int(item.get("index", 0)),
                        mode=item.get("mode", ""), lsb=_int(item["lsb"]) if "lsb" in item else None)
            self.by_msg[(b.status, b.data1)] = b
            if b.lsb is not None:
                self.lsb_of[(b.status, b.lsb)] = b
        self.outputs: dict[str, list[Output]] = {}
        for name, items in data.get("outputs", {}).items():
            self.outputs[name] = [Output(int(o.get("deck", 0)), _int(o["status"]), _int(o["data1"]),
                                         o.get("kind", "note")) for o in items]

    # ------------------------------------------------------------------ archivos
    @classmethod
    def load(cls, filename: str) -> "Mapping":
        for folder in (data_dir() / "mappings", resource_path("mappings"),
                       Path(__file__).resolve().parent.parent / "mappings"):
            p = folder / filename
            if p.exists():
                return cls(json.loads(p.read_text(encoding="utf-8")))
        raise FileNotFoundError(filename)

    @staticmethod
    def available() -> list[str]:
        names = set()
        for folder in (data_dir() / "mappings", resource_path("mappings"),
                       Path(__file__).resolve().parent.parent / "mappings"):
            if folder.exists():
                names.update(p.name for p in folder.glob("*.json"))
        return sorted(names)

    def save_user_copy(self, filename: str) -> Path:
        folder = data_dir() / "mappings"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / filename
        path.write_text(json.dumps(self.raw, indent=2), encoding="utf-8")
        return path

    def set_binding(self, entry: dict) -> None:
        """Reemplaza (o agrega) una entrada; usada por MIDI Learn."""
        inputs = self.raw.setdefault("inputs", [])
        key = (entry["action"], entry.get("deck", 0), entry.get("index", 0), entry.get("mode", ""))
        inputs[:] = [e for e in inputs if (e["action"], e.get("deck", 0), e.get("index", 0), e.get("mode", "")) != key]
        inputs.append(entry)
        self.__init__(self.raw)

    def matches_port(self, port_name: str) -> bool:
        low = port_name.lower()
        return any(m in low for m in self.port_match)
