# Controlador MIDI

## Cómo se comunica

Los controladores Pioneer DDJ son dispositivos **MIDI USB "class compliant"**: Windows los reconoce
sin driver especial (Pioneer ofrece un driver ASIO opcional para su tarjeta de sonido interna).
La app abre el puerto MIDI con `mido` + `python-rtmidi`:

* **Entradas**: cada botón envía *Note On* (velocidad 127 al pulsar, 0 al soltar); faders y
  perillas envían *Control Change*. Los faders son de 14 bits (MSB + LSB).
* **Salidas (LEDs)**: enviar *Note On* con 127 enciende el LED del botón, 0 lo apaga.
  El medidor de nivel del canal es un *Control Change* 0–127.

> En Windows un puerto MIDI no se comparte: cierra rekordbox, Serato y cualquier otra app DJ.

## Mapeo DDJ-FLX4 / DDJ-400 (`grabadeck/mappings/pioneer_ddj_flx4_400.json`)

| Control | Deck 1 | Deck 2 | Tipo |
|---|---|---|---|
| PLAY/PAUSE (+LED) | `90 0B` | `91 0B` | botón |
| CUE (+LED) | `90 0C` | `91 0C` | botón |
| SHIFT | `90 3F` | `91 3F` | botón |
| Jog lateral | `B0 21` | `B1 21` | relativo (64 = quieto) |
| Jog superior | `B0 22`/`B0 23` | `B1 22`/`B1 23` | relativo |
| SHIFT + jog | `B0 29` | `B1 29` | relativo |
| Tempo | `B0 00` + `B0 20` | `B1 00` + `B1 20` | 14 bits |
| Fader de canal | `B0 13` + `B0 33` | `B1 13` + `B1 33` | 14 bits |
| LOAD | `96 46` | `96 47` | botón |
| HOT CUE 1–8 (+LED) | `97 00`–`97 07` | `99 00`–`99 07` | botón |
| SHIFT + HOT CUE (borrar) | `98 00`–`98 07` | `9A 00`–`9A 07` | botón |
| Medidor de nivel (LED) | `B0 02` | `B1 02` | salida CC |
| Animación "pista cargada" | `9F 00` | `9F 01` | salida |
| BROWSE girar | `B6 40` | | relativo (complemento a 2) |
| BROWSE pulsar / SHIFT+pulsar | `96 41` / `96 42` | | botón |
| Crossfader | `B6 1F` + `B6 3F` | | 14 bits |

Los pads solo envían `97`/`99` cuando el controlador está en **modo HOT CUE** (botón de modo
de pads del propio equipo).

Fuente de los números: *MIDI Message List* de Pioneer DJ y los mapeos públicos de Mixxx. El
script `tools/generate_mapping.py` regenera el JSON.

## Otros controladores

1. Conecta el controlador y pulsa **MIDI Learn…** en la pestaña Reproducción.
2. Elige la acción (y deck/pad), pulsa **Aprender** y mueve o pulsa el control.
   Para faders de 14 bits elige *Absoluto 14 bits* y mueve el fader despacio.
3. **Guardar como mapeo personal** → `%APPDATA%\GrabaDeck\mappings\mapeo_personal.json`.

Para los LEDs de otros modelos, edita la sección `outputs` del JSON (mismo formato que el del FLX4).
`python tools/midi_monitor.py` muestra en consola todo lo que envía el controlador.
