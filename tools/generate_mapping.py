"""Genera el mapeo MIDI de Pioneer DDJ-FLX4 / DDJ-400 (mismos mensajes MIDI).

Fuente de referencia de los números MIDI: mapeos públicos de Mixxx
(res/controllers/Pioneer-DDJ-FLX4.midi.xml y Pioneer-DDJ-400.midi.xml) y la
"MIDI Message List" oficial de Pioneer DJ.

Uso:  python tools/generate_mapping.py
"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "grabadeck" / "mappings" / "pioneer_ddj_flx4_400.json"


def h(v: int) -> str:
    return f"0x{v:02X}"


inputs = []
for d in (0, 1):
    note, cc = 0x90 + d, 0xB0 + d
    pads, pads_shift = 0x97 + 2 * d, 0x98 + 2 * d
    inputs += [
        {"action": "play", "deck": d, "status": h(note), "data1": h(0x0B), "type": "button"},
        {"action": "cue", "deck": d, "status": h(note), "data1": h(0x0C), "type": "button"},
        {"action": "shift", "deck": d, "status": h(note), "data1": h(0x3F), "type": "button"},
        {"action": "jog_touch", "deck": d, "status": h(note), "data1": h(0x36), "type": "button"},
        {"action": "jog", "deck": d, "status": h(cc), "data1": h(0x21), "type": "relative64", "mode": "bend"},
        {"action": "jog", "deck": d, "status": h(cc), "data1": h(0x22), "type": "relative64", "mode": "scratch"},
        {"action": "jog", "deck": d, "status": h(cc), "data1": h(0x23), "type": "relative64", "mode": "scratch"},
        {"action": "jog", "deck": d, "status": h(cc), "data1": h(0x29), "type": "relative64", "mode": "search"},
        {"action": "tempo", "deck": d, "status": h(cc), "data1": h(0x00), "lsb": h(0x20), "type": "abs14"},
        {"action": "volume", "deck": d, "status": h(cc), "data1": h(0x13), "lsb": h(0x33), "type": "abs14"},
        {"action": "load", "deck": d, "status": "0x96", "data1": h(0x46 + d), "type": "button"},
    ]
    for i in range(8):
        inputs.append({"action": "hotcue", "deck": d, "index": i, "status": h(pads), "data1": h(i), "type": "button"})
        inputs.append({"action": "hotcue_clear", "deck": d, "index": i, "status": h(pads_shift), "data1": h(i), "type": "button"})

inputs += [
    {"action": "browse_turn", "status": "0xB6", "data1": "0x40", "type": "relative2c"},
    {"action": "browse_press", "status": "0x96", "data1": "0x41", "type": "button"},
    {"action": "browse_press_shift", "status": "0x96", "data1": "0x42", "type": "button"},
    {"action": "crossfader", "status": "0xB6", "data1": "0x1F", "lsb": "0x3F", "type": "abs14"},
]

outputs = {
    "play": [{"deck": d, "status": h(0x90 + d), "data1": "0x0B"} for d in (0, 1)],
    "cue": [{"deck": d, "status": h(0x90 + d), "data1": "0x0C"} for d in (0, 1)],
    "hotcue": [{"deck": d, "status": h(s), "data1": "0x00"} for d in (0, 1) for s in (0x97 + 2 * d, 0x98 + 2 * d)],
    "vu": [{"deck": d, "status": h(0xB0 + d), "data1": "0x02", "kind": "cc"} for d in (0, 1)],
    "load_anim": [{"deck": d, "status": "0x9F", "data1": h(d)} for d in (0, 1)],
}

mapping = {
    "name": "Pioneer DDJ-FLX4 / DDJ-400",
    "port_match": ["DDJ-FLX4", "DDJ-400"],
    "notes": "Los pads envían HOT CUE solo con el modo HOT CUE activo en el controlador. SHIFT+pad borra el hot cue.",
    "inputs": inputs,
    "outputs": outputs,
}

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(mapping, indent=2), encoding="utf-8")
print("Escrito", OUT, len(inputs), "entradas")
