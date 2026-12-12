"""Monitor MIDI por consola: muestra todo lo que envía el controlador.

Uso:   python tools/midi_monitor.py            (lista puertos y abre el primero DDJ/Pioneer)
       python tools/midi_monitor.py "DDJ-FLX4"  (abre el puerto que contenga ese texto)
       python tools/midi_monitor.py --leds      (además, enciende/apaga los pads del deck 1 para probar LEDs)

Ciérralo con Ctrl+C. Recuerda cerrar rekordbox/Serato: en Windows solo una app puede usar el puerto.
"""
import sys
import time

import mido


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    ins = mido.get_input_names()
    print("Entradas MIDI:", ins)
    print("Salidas MIDI:", mido.get_output_names())
    want = args[0].lower() if args else ""
    name = next((p for p in ins if want and want in p.lower()), None) or \
        next((p for p in ins if "ddj" in p.lower() or "pioneer" in p.lower()), None) or (ins[0] if ins else None)
    if not name:
        print("No hay dispositivos MIDI.")
        return
    print(f"Escuchando «{name}» … (Ctrl+C para salir)")
    if "--leds" in sys.argv:
        out_name = next((o for o in mido.get_output_names() if o.split(" ")[0] in name), None)
        if out_name:
            with mido.open_output(out_name) as out:
                for i in range(8):
                    out.send(mido.Message.from_bytes([0x97, i, 0x7F]))
                    time.sleep(0.15)
                for i in range(8):
                    out.send(mido.Message.from_bytes([0x97, i, 0x00]))
    with mido.open_input(name) as port:
        try:
            for msg in port:
                b = msg.bytes()
                print(" ".join(f"0x{x:02X}" for x in b), "\t", msg)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
