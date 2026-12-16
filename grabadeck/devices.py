"""Reconocer qué tipo de salida de audio es cada dispositivo, por su nombre.

Windows nombra las salidas según el puerto y el driver: «Headphones (Realtek(R) Audio)»
es el jack de audífonos, «Altavoces (…)» los parlantes, «Línea (2- DDJ-400)» la
tarjeta del controlador, «… (NVIDIA High Definition Audio)» la salida HDMI, etc.
«WASAPI», «MME», «DirectSound» y «WDM-KS» no son tipos de audífonos: son las distintas
formas que tiene Windows de enviar audio a un mismo dispositivo (WASAPI es la moderna).
"""
from __future__ import annotations

_KINDS = [
    # (tipo, ícono, palabras clave en el nombre)
    ("dj", "\U0001F39B", ("ddj", "pioneer", "rekordbox", "serato", "flx", "xdj", "traktor", "numark",
                          "hercules", "denon dj", "rane", "roland dj")),
    ("headphones", "\U0001F3A7", ("headphone", "auricular", "audífono", "audifono", "headset", "cascos",
                                  "earphone", "earbud", "airpods", "buds", "hands-free", "manos libres")),
    ("bluetooth", "\U0001F4F6", ("bluetooth", " bt ", "bt-", "jbl", "bose", "sony wh", "sony wf")),
    ("hdmi", "\U0001F5A5", ("hdmi", "displayport", "display audio", "nvidia", "amd high definition",
                            "intel(r) display", "monitor", "tv", "televis")),
    ("usb", "\U0001F50C", ("usb",)),
    ("line", "\U0001F50A", ("línea", "linea", "line out", "line ", "spdif", "s/pdif", "digital", "optical")),
    ("speakers", "\U0001F50A", ("altavoces", "speakers", "speaker", "parlante", "bocina")),
]

KIND_LABELS = {"dj": "controlador DJ", "headphones": "audífonos", "bluetooth": "Bluetooth", "hdmi": "HDMI / pantalla",
               "usb": "USB", "line": "salida de línea", "speakers": "altavoces", "other": "salida de audio"}


def device_kind(name: str) -> str:
    low = f" {name.lower()} "
    for kind, _icon, words in _KINDS:
        if any(w in low for w in words):
            return kind
    return "other"


def kind_icon(name: str) -> str:
    kind = device_kind(name)
    return next((ic for k, ic, _w in _KINDS if k == kind), "\U0001F508")


def pretty(name: str) -> str:
    """Nombre con ícono del tipo de salida, p. ej. «🎧 Headphones (Realtek(R) Audio)»."""
    return f"{kind_icon(name)} {name}"
