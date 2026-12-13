# GrabaDeck

Aplicación de escritorio para Windows con dos secciones:

* **Grabación**: graba *solo* el audio del sistema (WASAPI loopback), sin pérdida de calidad,
  y **detiene la grabación automáticamente cuando termina la canción**. Cada canción se guarda
  como **WAV** (sin pérdida) o **MP3** (320 kbps). Botón **DETENER** para parar a mano.
* **Reproducción**: dos decks con CUE y **8 HOT CUEs**, listas de reproducción propias,
  explorador de archivos y control con un **controlador Pioneer DJ (DDJ-FLX4 / DDJ-400)**:
  botones que se iluminan, perilla BROWSE para navegar listas y carpetas, botones LOAD y pads.

> Hecho en Python 3.10+ con PySide6 (Qt). Licencia del código: la que elijas para tu repositorio.

---

## 1. Instalación rápida (desde el código)

1. Instala **Python 3.11 o 3.12 (64 bits)** desde python.org (marca *Add python.exe to PATH*).
2. Extrae el proyecto en tu repositorio y haz doble clic en **`run.bat`**.
   La primera vez crea un entorno virtual `.venv` e instala las dependencias.

Manual:

```bat
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

### Crear el ejecutable `.exe` y el instalador para el cliente

* **`build_exe.bat`** → `dist\GrabaDeck\GrabaDeck.exe` (carpeta portable, ya con el logo).
* **`build_installer.bat`** → `instalador\GrabaDeck-Setup-0.2.0.exe`: un solo archivo para enviar al
  cliente, con accesos directos en el menú Inicio y (opcional) el escritorio, y desinstalador.
  Requiere [Inno Setup 6](https://jrsoftware.org/isinfo.php), gratis: `winget install JRSoftware.InnoSetup`.
  La versión del instalador se cambia en `installer.iss` (`MyAppVersion`).

El logo está en `grabadeck/assets/` (`icon.ico`, `icon.png`, `logo.png`); se regenera con
`python tools/make_icon.py` (requiere `cairocffi` y `pillow`).

### Opcional

* **FFmpeg** en el PATH permite reproducir `.m4a`, `.aac` y `.wma`. Sin FFmpeg se reproducen
  MP3, WAV, FLAC, OGG/Opus y AIFF.

---

## 2. Grabación

1. Elige la **fuente**: normalmente la salida predeterminada (altavoces/audífonos). Se graba
   exactamente lo que suena por ese dispositivo.
2. Pulsa **GRABAR** y dale *play* a la música (Spotify, YouTube, etc.). El silencio previo se recorta.
3. Cuando la canción termina, la grabación se detiene sola y aparece en *Canciones grabadas*.
   El botón **💾 GUARDAR COMO…** se ilumina: ábrelo, elige carpeta, nombre y tipo (**WAV** o **MP3**).
   Cada fila tiene también su propio *Guardar como…* y 📂 para ver el archivo guardado en el Explorador.
   (O activa *Guardar automáticamente* para que se guarde sin preguntar.)
4. **DETENER** corta en cualquier momento (se recorta el silencio final).

**Seguir grabando** (casilla): en vez de parar, cada canción siguiente queda como un archivo
distinto. Ideal para grabar una lista completa.

**Fuente de prueba**: la última opción del selector simula la captura con un archivo (a 1x, 4x o 10x)
para probar y ajustar la detección sin reproducir nada.

### Calidad

Se captura en el formato del mezclador de Windows (normalmente **float 32 bits, 48 kHz**) sin
remuestrear. El WAV "32 bits float" es idéntico, bit a bit, a lo capturado. El MP3 siempre
comprime con pérdida (inherente al formato). Consejo: deja el volumen de la app reproductora al
100 % y quita ecualizadores/"mejoras de audio" de Windows si quieres la señal original.

### ¿Cómo sabe que terminó la canción?

Ver **[docs/DETECCION_FIN_DE_CANCION.md](docs/DETECCION_FIN_DE_CANCION.md)**. Resumen:

| Situación | Cómo se resuelve |
|---|---|
| Silencio entre canciones | Silencio sostenido ≥ *Silencio para cortar* (2 s) y la canción dura ≥ *Duración mínima* |
| Silencio **intencional** dentro de la canción | Si Windows informa que a la pista le quedan segundos, el silencio **no** corta (hasta *Silencio intencional máx.*). Sin metadatos: sube *Silencio para cortar* |
| Lista **sin pausa** (gapless) / pausa muy corta | Windows informa el **cambio de título** → corte en el punto de menor energía cerca del cambio |
| Sin metadatos y sin pausa | Opción experimental *Detectar transiciones casi sin silencio* (puede cortar en pausas dramáticas) |
| Pulsas GRABAR al final de otra canción | Ese trozo (< duración mínima) se marca como *fragmento* y la grabación continúa con la siguiente |

Los metadatos provienen de los *System Media Transport Controls* de Windows (los que ves en el
panel de volumen): Spotify, Chrome/Edge, Firefox, el Reproductor de Windows, Tidal, Deezer, etc.

---

## 3. Reproducción y controlador

* **Explorador** (carpetas del equipo), **Listas de reproducción** (crear, renombrar, eliminar,
  agregar pistas arrastrando, ordenar ▲▼, quitar) y **tabla de pistas** con búsqueda.
* **Decks A y B**: PLAY/PAUSA, CUE estilo CDJ, 8 HOT CUEs (se guardan por pista), volumen, tempo
  (±8 %, varispeed), crossfader y master. Arrastra archivos a un deck para cargarlos.

### Biblioteca: guardado automático (como Serato / rekordbox)

* **No se copia la música.** La app guarda la *ruta* de cada archivo, el orden de tus listas y los
  puntos CUE/HOT CUE en `%APPDATA%\GrabaDeck\library.json`. Todo se guarda al instante (verás
  *✔ Guardado*); al reabrir la app, listas y hot cues siguen ahí. La columna *Hot cues* muestra ◆ por cada uno.
* **Archivos movidos, renombrados o borrados**: la pista aparece en rojo y arriba sale un aviso.
  *Buscar archivos perdidos…* te pide la carpeta donde está ahora tu música y los reubica por nombre,
  **conservando sus hot cues**. *Quitarlos de las listas* limpia los que ya no existen.
* **Biblioteca ▾**: exportar/importar listas en **M3U** (las abren VLC, Serato, rekordbox, etc.),
  guardar/restaurar una **copia de seguridad** completa (para pasar la biblioteca a otro PC) y abrir la
  carpeta de datos. Además, cada vez que se abre la app se guarda una copia automática (las últimas 20).

### Salida de audio (por dónde suena)

En la barra **🔊 Salida de audio** de la pestaña Reproducción elige el dispositivo y pulsa **Aplicar**.
Para que suene por las salidas del controlador (MASTER, BOOTH, audífonos) elige el que lleva el ícono
🎛 (p. ej. *Altavoces (DDJ-FLX4)*), preferiblemente la versión **WASAPI**. En **Canales**, en los
Pioneer normalmente **1-2 = MASTER** y **3-4 = AUDÍFONOS**. La elección se guarda. Si conectas el
controlador con la app abierta, pulsa **↻** (o espera: se busca solo al detectar el controlador).
Si el dispositivo elegido se desconecta, la app vuelve a la salida predeterminada de Windows.

### Pioneer DDJ-FLX4 / DDJ-400

Se conecta solo al enchufarlo (también lo detecta si lo conectas con la app abierta).
**Cierra rekordbox y Serato**: en Windows solo una aplicación puede usar el puerto MIDI.

| Control | Acción |
|---|---|
| PLAY/PAUSE | Reproducir / pausar (LED: fijo sonando, parpadea en pausa) |
| CUE | En pausa: fija el CUE y previsualiza mientras lo mantienes. Sonando: vuelve al CUE |
| Pads en modo **HOT CUE** | Pad vacío: crea el hot cue. Pad con hot cue: salta a ese punto (en pausa, suena mientras lo mantienes) |
| SHIFT + pad | Borra el hot cue |
| Perilla BROWSE (girar) | Mueve la selección en el panel con borde verde |
| BROWSE (pulsar) | Entrar: carpeta/lista → muestra sus pistas y pasa a la tabla; desde la tabla vuelve |
| SHIFT + BROWSE | Alterna entre Explorador y Listas |
| LOAD (deck 1 / 2) | Carga la pista seleccionada. Si estás sobre una carpeta o lista, la abre y carga la primera pista |
| Jog | Lateral: *pitch bend*; superior: ajuste fino; SHIFT + jog: búsqueda rápida |
| Faders de canal, crossfader, tempo | Volumen, mezcla A/B, velocidad |

LEDs que se iluminan: PLAY, CUE, los 8 pads de hot cue (encendidos los que tienen punto
asignado), el medidor de nivel de cada canal y la animación de "pista cargada".

**Otro controlador** (DDJ-200, DDJ-SB3, DDJ-REV1…): botón **MIDI Learn…** para asignar cada
control, y se guarda como mapeo personal. Detalles en **[docs/CONTROLADOR_MIDI.md](docs/CONTROLADOR_MIDI.md)**.

---

## 4. Estructura del proyecto

```
main.py                      punto de entrada
grabadeck/
  recording/
    capture.py               WASAPI loopback (PyAudioWPatch) + fuente de prueba
    detector.py              detector de fin de canción (puro, con pruebas)
    media_session.py         título/tiempo de Windows (SMTC, pywinrt)
    recorder.py              hilo de grabación, archivo de sesión y segmentos
    exporter.py              WAV / MP3 (LAME) + etiquetas
  player/                    decodificación, deck (cue, hot cues, jog) y motor de mezcla
  library/                   listas de reproducción y cues (JSON en %APPDATA%\GrabaDeck)
  midi/                      mapeo JSON + controlador (entradas y LEDs)
  mappings/                  pioneer_ddj_flx4_400.json
  ui/                        interfaz (PySide6)
tests/test_detector.py       pruebas del detector con audio sintético
tools/                       monitor MIDI y generador del mapeo
```

Datos del usuario: `%APPDATA%\GrabaDeck` (ajustes, listas, cues, mapeos personales).
Sesiones temporales de grabación: `%LOCALAPPDATA%\GrabaDeck\sessions` (se borran al cerrar;
la sesión ocupa ~1,4 GB por hora a 48 kHz estéreo float).

Pruebas: `pip install -r requirements-dev.txt` y `pytest`.

---

## 5. Créditos y referencias

* Números MIDI del DDJ-FLX4/DDJ-400 verificados con los mapeos públicos de **Mixxx**
  (`res/controllers/Pioneer-DDJ-FLX4.midi.xml`, `Pioneer-DDJ-400.midi.xml`) y la
  *MIDI Message List* de Pioneer DJ. No se copió código de Mixxx (GPL): solo los números de los mensajes.
* Captura: [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) · MP3: [lameenc](https://github.com/chrisstaite/lameenc) ·
  Metadatos: [pywinrt](https://github.com/pywinrt/pywinrt) · MIDI: [mido](https://github.com/mido/mido) + python-rtmidi.
