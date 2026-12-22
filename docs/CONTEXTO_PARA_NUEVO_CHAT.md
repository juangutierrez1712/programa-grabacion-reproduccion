# Contexto del proyecto GrabaDeck (para continuar el desarrollo en un chat nuevo)

## Qué es
Aplicación de escritorio para **Windows** en **Python 3.12 + PySide6** (Qt), para un cliente músico/DJ.
Dos pestañas (la grabación se separó en un programa independiente en la v0.6.0;
ver `docs/PROMPT_GRABADORA.md`):

1. **Reproducción**: 2 decks (CUE estilo CDJ, 16 HOT CUEs por pista — 1-8 también con los pads del DDJ, 9-16 solo clic —, tempo varispeed, jog, volumen,
   crossfader), waveform grande con zoom y **audio scrubbing**, explorador de archivos a todo el alto,
   salida de audio seleccionable (incluida la tarjeta del controlador, par de canales 1-2/3-4).
2. **Playlists**: listas guardadas automáticamente (solo rutas + cues, como Serato/rekordbox),
   cada panel (central y Mix) con controles propios; por defecto suena en orden y se detiene; bucles
   canción / lista / sistema (autoplay.py, por grupo "playlist" y "mix"); precarga; menú ⋮; reordenar
   arrastrando; y el panel **Mix** (lista temporal en memoria, no se guarda).

Controlador: **Pioneer DDJ-400 / DDJ-FLX4** por MIDI (mido + python-rtmidi), con LEDs, perilla BROWSE
(navega la pestaña visible), LOAD, pads HOT CUE, jog, faders. Mapeo en JSON + MIDI Learn.

## Estructura
```
main.py                        arranque (tema oscuro, icono, español, registro de cierres en crash.log)
grabadeck/
  player/deck.py engine.py     decks, scrubbing, mezcla y salida (sounddevice, WASAPI auto_convert)
  player/autoplay.py           cola de reproducción continua (pura, con pruebas)
  player/decoder.py            decodificación + análisis de waveform por colores
  library/store.py             biblioteca JSON en %APPDATA%\GrabaDeck (playlists, cues, Mix en memoria)
  midi/                        mapeo y controlador
  devices.py                   tipos de salida de audio e íconos
  ui/                          main_window, player_tab, playlists_tab, library_panel, deck_widget,
                               scroll_wave, widgets, track_menu, midi_learn, theme, icons,
                               file_dialogs, device_watcher
tests/                         pytest (autoplay)
tools/                         generador del mapeo MIDI, monitor MIDI, generador del icono
installer.iss, build_exe.bat, build_installer.bat   .exe con PyInstaller e instalador con Inno Setup
```

## Cómo se prueba sin Windows
La UI se prueba con `QT_QPA_PLATFORM=offscreen`, sustituyendo `sounddevice` por un módulo falso
(dispositivos WASAPI con sus canales y frecuencias) y simulando los mensajes MIDI con
`PlayerTab._on_midi(...)`. Pruebas unitarias: `pytest`. Lo que solo se puede verificar en el PC
del cliente: salida real por la tarjeta del DDJ, MIDI/LEDs reales y la detección de audífonos.

## Reglas aprendidas (no repetir errores)
* En Qt, una `lambda x=valor:` conectada a `clicked`/`triggered` recibe el `checked` en `x`:
  usar siempre `lambda *_, x=valor:`.
* Salida de audio: abrir con los canales del dispositivo y `sd.WasapiSettings(auto_convert=True)`;
  si falla, caer a la predeterminada. Bloque 1024 y latencia 0,05 s (la UI no debe cortar el audio).
* El vigilante de dispositivos lee el registro (MMDevices\Audio\Render); NO abrir PortAudio ni
  dispositivos para "consultar": eso causaba cortes en la reproducción.
* PLAY/PAUSA deben terminar cualquier scrubbing en curso (un roce del jog lo inicia).
* Hot cues: saltar y quedar sonando (los pads del DDJ envían "soltado" casi al instante).
* Textos largos (títulos, rutas, dispositivos) deben usar `shrinkable()` (theme.py) y las pestañas
  van dentro de QScrollArea, para que la ventana nunca sea más ancha que la pantalla.
* Comprobar el tamaño mínimo de la ventana tras agregar barras de botones (objetivo: cabe en 1366×728).
* Íconos: usar `ui/icons.py` (dibujados, alto contraste), no emojis (en Windows salen azules y pequeños).
* Diálogos de archivo de Qt (AA_DontUseNativeDialogs): el nativo de Windows carga extensiones del
  Explorador dentro del programa.
* Ventanas de archivo: usar `ui/file_dialogs.py` (recuerda carpetas, flechas blancas, importar carpeta
  solo con audios). Al aceptar arrastres usar SIEMPRE Qt.CopyAction (con «mover» Windows borra el original).
* Dispositivos: `ui/device_watcher.py` (vigilante único) avisa a Reproducción, Playlists y el explorador
  (salidas leídas del registro de Windows, unidades con QStorageInfo). «Predeterminada» = default WASAPI actual.
  Tipos de salida e íconos en `devices.py`.
* Ícono en barra de tareas: ventana con PNG (`_app_icon` en main.py) + AppUserModelID «GrabaDeck.App»
  igual en main.py y en los accesos directos de installer.iss.

## Estado
Versión 0.6.0. Si el programa se cierra de golpe, el motivo queda en `%APPDATA%\GrabaDeck\crash.log`.
