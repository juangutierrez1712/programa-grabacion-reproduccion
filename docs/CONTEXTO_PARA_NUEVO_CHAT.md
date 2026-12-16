# Contexto del proyecto GrabaDeck (para continuar el desarrollo en un chat nuevo)

## Qué es
Aplicación de escritorio para **Windows** en **Python 3.12 + PySide6** (Qt), para un cliente músico/DJ.
Tres pestañas:

1. **Grabación**: graba el audio del sistema (WASAPI loopback con PyAudioWPatch, float 32 bits sin
   remuestrear) y **detecta sola el final de cada canción**; exporta WAV o MP3 (LAME 320 kbps).
2. **Reproducción**: 2 decks (CUE estilo CDJ, 16 HOT CUEs por pista — 1-8 también con los pads del DDJ, 9-16 solo clic —, tempo varispeed, jog, volumen,
   crossfader), waveform grande con zoom y **audio scrubbing**, explorador de archivos a todo el alto,
   salida de audio seleccionable (incluida la tarjeta del controlador, par de canales 1-2/3-4).
3. **Playlists**: listas guardadas automáticamente (solo rutas + cues, como Serato/rekordbox),
   cada panel (central y Mix) con controles propios; por defecto suena en orden y se detiene; bucles
   canción / lista / sistema (autoplay.py, por grupo "playlist" y "mix"); precarga; menú ⋮; reordenar
   arrastrando; y el panel **Mix** (lista temporal en memoria, no se guarda).

Controlador: **Pioneer DDJ-400 / DDJ-FLX4** por MIDI (mido + python-rtmidi), con LEDs, perilla BROWSE
(navega la pestaña visible), LOAD, pads HOT CUE, jog, faders. Mapeo en JSON + MIDI Learn.

## Estructura
```
main.py                        arranque (tema oscuro, icono, registro de cierres en crash.log)
grabadeck/
  recording/detector.py        detector de fin de canción (puro, con pruebas)
  recording/capture.py         WASAPI loopback, selección de fuente, candado _PA_LOCK (PortAudio no es thread-safe)
  recording/recorder.py        hilo de grabación, ganancia, monitor, segmentos, watchdog de desconexión
  recording/media_session.py   metadatos de Windows (SMTC) vía pywinrt
  recording/exporter.py        WAV/MP3 + etiquetas
  player/deck.py engine.py     decks, scrubbing, mezcla y salida (sounddevice)
  player/autoplay.py           cola de reproducción continua (pura, con pruebas)
  player/decoder.py            decodificación + análisis de waveform por colores
  library/store.py             biblioteca JSON en %APPDATA%\GrabaDeck (playlists, cues, Mix en memoria)
  midi/                        mapeo y controlador
  ui/                          main_window, record_tab, player_tab, playlists_tab, library_panel,
                               deck_widget, scroll_wave, widgets, track_menu, midi_learn, theme
tests/                         pytest (detector y autoplay)
tools/                         generador del mapeo MIDI, monitor MIDI, generador del icono
installer.iss, build_exe.bat, build_installer.bat   .exe con PyInstaller e instalador con Inno Setup
```

## Cómo se prueba sin Windows
La UI se prueba con `QT_QPA_PLATFORM=offscreen`, simulando la captura con `FileSimulationBackend`
y sustituyendo `list_loopback_devices` / `WasapiLoopbackBackend` por objetos falsos. Las pruebas
unitarias: `pytest`. Lo que solo se puede verificar en el PC del cliente: captura real WASAPI,
salida por la tarjeta del DDJ, MIDI/LEDs reales y metadatos de Spotify/navegador.

## Reglas aprendidas (no repetir errores)
* En Qt, una `lambda x=valor:` conectada a `clicked`/`triggered` recibe el `checked` en `x`:
  usar siempre `lambda *_, x=valor:`.
* No usar PyAudio/PortAudio desde dos hilos a la vez: todo pasa por `_PA_LOCK` en capture.py.
* Textos largos (títulos, rutas, dispositivos) deben usar `shrinkable()` (theme.py) y las pestañas
  van dentro de QScrollArea, para que la ventana nunca sea más ancha que la pantalla.
* Comprobar el tamaño mínimo de la ventana tras agregar barras de botones (objetivo: cabe en 1366×728).
* Íconos: usar `ui/icons.py` (dibujados, alto contraste), no emojis (en Windows salen azules y pequeños).
* Diálogos de archivo de Qt (AA_DontUseNativeDialogs): el nativo de Windows carga extensiones del
  Explorador dentro del programa. No consultar dispositivos de audio mientras hay un diálogo abierto.
* Ventanas de archivo: usar `ui/file_dialogs.py` (recuerda carpetas, flechas blancas, importar carpeta
  solo con audios). Al aceptar arrastres usar SIEMPRE Qt.CopyAction (con «mover» Windows borra el original).
* Valores por defecto pedidos por el cliente: ganancia −12 dB al abrir; «Guardar como» en MP3.
* Dispositivos: `ui/device_watcher.py` (vigilante único) avisa a Grabación, Reproducción y el explorador
  (salidas por loopback WASAPI, unidades con QStorageInfo). «Predeterminada» = default WASAPI actual.
  Tipos de salida e íconos en `devices.py`.
* Ícono en barra de tareas: ventana con PNG (`_app_icon` en main.py) + AppUserModelID «GrabaDeck.App»
  igual en main.py y en los accesos directos de installer.iss.
* Grabaciones: cada sesión escribe `sesion-*.f32` + `.json` con sus canciones; al arrancar
  `find_recoverable_sessions()` ofrece recuperar lo no guardado.

## Estado
Versión 0.5.3. Si el programa se cierra de golpe, el motivo queda en `%APPDATA%\GrabaDeck\crash.log`.
