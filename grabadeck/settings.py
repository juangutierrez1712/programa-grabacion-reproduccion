"""Configuración persistente en JSON (sencilla, legible y editable a mano)."""
from __future__ import annotations

import json
import os
from copy import deepcopy
from typing import Any

from .paths import data_dir, default_music_dir

DEFAULTS: dict[str, Any] = {
    "recording": {
        "device": "",                 # nombre del dispositivo loopback ("" = salida predeterminada)
        "silence_db": -50.0,          # umbral absoluto de silencio (dBFS)
        "min_silence_s": 2.0,         # silencio necesario para declarar fin de canción
        "min_song_s": 30.0,           # no cortar antes de esto (evita cortes en intros)
        "max_intentional_silence_s": 12.0,  # si los metadatos dicen "la canción sigue", cortar igual tras esto
        "use_metadata": True,         # usar título/tiempo de Windows (Spotify, navegador, etc.)
        "tight_transitions": False,   # detectar transiciones casi sin silencio por caída de energía
        "chain": False,               # seguir grabando la siguiente canción como un archivo nuevo
        "trim_silence": True,         # recortar silencio al inicio y al final
        "wav_subtype": "FLOAT",       # FLOAT (exacto), PCM_24, PCM_16
        "mp3_bitrate": 320,
        "auto_save": False,
        "auto_save_format": "mp3",
        "auto_save_dir": str(default_music_dir()),
        "last_export_dir": str(default_music_dir()),
        "last_save_format": "mp3",
        "gain_db": -12.0,             # ganancia de grabación en dB (siempre arranca en -12)
    },
    "player": {
        "output_device": "",          # "Nombre (API)"; "" = predeterminada de Windows
        "output_channel_offset": 0,   # 0 = canales 1-2, 2 = canales 3-4...
        "tempo_range": 0.08,
        "invert_tempo": False,
        "last_folder": str(default_music_dir()),
        "master_volume": 1.0,
    },
    "playlists": {                    # reproducción continua (pestaña Playlists)
        "deck": 0, "mix_deck": 0,
        "playlist": {"repeat_one": False, "repeat": False, "system": False},
        "mix": {"repeat_one": False, "repeat": False},
    },
    "midi": {
        "port": "",                   # "" = autodetectar (DDJ / Pioneer)
        "mapping": "pioneer_ddj_flx4_400.json",
    },
}


def _merge(base: dict, override: dict) -> dict:
    out = deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


class Settings:
    def __init__(self, path=None):
        self.path = path or (data_dir() / "settings.json")
        self.data = deepcopy(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                self.data = _merge(DEFAULTS, json.load(fh))
        except (OSError, ValueError):
            self.data = deepcopy(DEFAULTS)

    def save(self) -> None:
        tmp = str(self.path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def section(self, name: str) -> dict:
        return self.data.setdefault(name, {})
