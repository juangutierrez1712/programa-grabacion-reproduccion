"""Configuración persistente en JSON (sencilla, legible y editable a mano)."""
from __future__ import annotations

import json
import os
from copy import deepcopy
from typing import Any

from .paths import data_dir, default_music_dir

DEFAULTS: dict[str, Any] = {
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
