# GrabaDeck

Aplicación de escritorio para Windows con dos secciones:

* **Grabación**: graba *solo* el audio del sistema (WASAPI loopback), sin pérdida de calidad,
  y **detiene la grabación automáticamente cuando termina la canción**. Cada canción se guarda
  como **WAV** (sin pérdida) o **MP3** (320 kbps). Botón **DETENER** para parar a mano.
* **Playlists**: pestaña propia para crear, renombrar, duplicar, ordenar y reproducir listas, con
  reproducción continua, bucle, salto a la siguiente playlist y aleatorio. Menú **⋮** por canción.
* **Reproducción**: dos decks con CUE y **16 HOT CUEs** (1-8 también desde el controlador), waveform con zoom y **audio scrubbing**,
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
* **`build_installer.bat`** → `instalador\GrabaDeck-Setup-0.5.3.exe`: un solo archivo para enviar al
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

1. En **Grabar lo que suena por** elige la salida de audio:
   * **⟳ Salida predeterminada de Windows**: se resuelve al pulsar GRABAR, así funciona igual con el
     portátil solo o con el controlador conectado (recomendado).
   * **🔗 La misma salida que Reproducción**: graba lo que suena por la salida elegida en Reproducción.
   * Un dispositivo concreto (los del controlador llevan 🎛). En dispositivos de 4 canales elige en
     **Canales** el par a grabar: en los Pioneer **1-2 = MASTER**, 3-4 = AUDÍFONOS.

   La lista se actualiza sola cada pocos segundos: al conectar el controlador aparece y se avisa; si la
   salida elegida se desconecta, se vuelve a la predeterminada. Debajo se ve exactamente qué se va a
   grabar (dispositivo, Hz y canales). Si durante la grabación no llega audio por esa salida, aparece
   un aviso en amarillo; si el dispositivo se desconecta, la grabación se detiene y conserva lo grabado.
2. Pulsa **GRABAR** y dale *play* a la música (Spotify, YouTube, etc.). El silencio previo se recorta.
3. Cuando la canción termina, la grabación se detiene sola y aparece en *Canciones grabadas*.
   El botón **💾 GUARDAR COMO…** se ilumina: ábrelo, elige carpeta, nombre y tipo. **MP3 es el formato
   por defecto**; WAV queda como segunda opción en «Archivos de tipo».
   Cada fila tiene también su propio *Guardar como…* y 📂 para ver el archivo guardado en el Explorador.
   (O activa *Guardar automáticamente* para que se guarde sin preguntar.)
4. **DETENER** corta en cualquier momento (se recorta el silencio final).

### Nivel y ganancia de grabación

El recuadro **Nivel de grabación** funciona como el medidor de Audacity:
* Barras L/R con escala en dBFS (−60 a 0), marca de pico retenido y línea azul del umbral de silencio.
* **Pico** actual de cada canal y **Máximo** alcanzado (amarillo desde −3 dB, rojo en 0 dB).
* **CLIP**: se enciende en rojo si la señal llegó a 0 dBFS (saturación). Clic para reiniciarlo.
* **🎚 Ganancia** de −24 a +12 dB. **Siempre empieza en −12 dB** (el botón **−12 dB** la restablece). Se puede mover
  durante la grabación y se aplica en float 32 bits, sin degradar la calidad. El detector de fin de
  canción analiza la señal original, así que la ganancia no cambia cuándo corta.
* **👂 Monitorear**: muestra el nivel sin grabar, para ajustar antes de empezar.
* **Ajustar al máximo**: calcula la ganancia para que el pico más alto medido quede en −1 dBFS.

Nivel recomendado: picos entre −6 y −1 dBFS. Si la saturación ya viene de la app que reproduce
(su volumen está demasiado alto), bajar la ganancia aquí no la quita: baja el volumen en esa app.

**Seguir grabando** (casilla): en vez de parar, cada canción siguiente queda como un archivo
distinto. Ideal para grabar una lista completa.

**🧪 Probar con archivo…** (junto a «Canciones grabadas») simula la captura con un archivo (a 1x, 4x o 10x) para probar y ajustar
la detección sin reproducir nada. Si en una grabación no se detecta ninguna canción, igual queda en la
lista como «Sin canción detectada», para guardarla o descartarla.

**Nada se pierde si el programa se cierra de golpe**: el audio se graba directamente al disco y cada
canción detectada se anota al momento. Al volver a abrir el programa aparece «Recuperar grabaciones»
con todo lo que no se había guardado (incluido lo que se estaba grabando en ese instante). Si ocurre
un cierre inesperado, el motivo queda en `%APPDATA%\GrabaDeck\crash.log`.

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
* **Decks A y B**: PLAY/PAUSA, CUE estilo CDJ, **16 HOT CUEs** por deck (se guardan por pista; 1-8 en la
  fila de arriba también con los pads del controlador, 9-16 en la fila de abajo solo con clic), volumen, tempo
  (±8 %, varispeed), crossfader y master. Arrastra archivos a un deck para cargarlos.

### Vista: mostrar u ocultar secciones

En la barra **Vista** de Reproducción:
* **▾ Ondas** y **▾ Decks y HOT CUEs** muestran u ocultan cada sección. Lo que se oculta deja su espacio
  al explorador de archivos y a la lista de pistas.
* **⤢ Solo explorador** oculta las dos; **⤡ Todo** las vuelve a mostrar.
* Con los decks ocultos aparece una franja compacta con lo que suena en A y B (título, tiempo y ▶/❚❚).
* La vista elegida se recuerda al volver a abrir la app.

### Waveform y audio scrubbing

Arriba de los decks hay un waveform grande por deck, como en Serato: el cabezal (línea blanca) queda
fijo en el centro y la onda avanza. Los colores indican el contenido: **rojo/naranja = graves** (bombo,
bajo), **verde/amarillo = medios**, **azul = agudos**.

* **Arrastrar** con el ratón o el trackpad (clic + arrastre): recorres la canción **oyéndola**, hacia
  adelante o hacia atrás. Al soltar sigue sonando si estaba sonando.
* **Rueda o dos dedos** en el trackpad: ajuste fino audible. **Shift** = pasos más grandes.
* **Ctrl + rueda** o los botones **+ / −**: zoom (de 2 a 32 segundos visibles).
* El tiempo exacto (con milésimas) aparece junto al cabezal; los HOT CUEs se ven como líneas de color
  numeradas y el CUE como un triángulo blanco.
* **Para poner un HOT CUE exacto**: arrastra hasta el punto y, sin soltar (o justo después), pulsa un pad
  vacío; el hot cue queda donde está el cabezal.
* El **jog** del controlador en pausa también hace scrubbing audible.

### Pestaña Playlists

* **Nueva, Renombrar, Duplicar, Eliminar** (no borra los archivos de música). Para cambiar el orden
  de las playlists, **arrástralas** arriba o abajo (o usa ▲▼).
* **Importar…**: convierte una **carpeta de canciones** en una playlist con el mismo nombre de la
  carpeta. Se puede navegar por cualquier carpeta, pero solo se importan las que contienen archivos de
  audio y **ninguna subcarpeta** (el botón «Importar» se activa solo en esas). También se puede
  **arrastrar la carpeta** desde el Explorador de Windows al espacio vacío de la lista de playlists.
  (Importar/Exportar listas M3U sigue disponible con clic derecho en la lista.)
* **Arrastrar desde el Explorador de Windows** a cualquier panel: sobre una playlist de la izquierda
  la añade a esa playlist; en el panel central, a la playlist abierta; en el Mix, al Mix. Las
  carpetas se añaden con todas sus canciones. Los archivos originales nunca se mueven ni se borran.
* Las ventanas para elegir archivos **recuerdan la última carpeta** usada (música, importar, guardar
  grabaciones…) y tienen flechas de navegación blancas.
* Cada panel (la playlist del centro y el Mix) tiene **sus propios controles**, que solo manejan la
  música de ese panel: **▶ Reproducir** (en Deck A o B), **⏮ anterior**, **⏯ pausar/reanudar** y
  **⏭ siguiente**. Por ejemplo, ⏯ del centro nunca pausa el Mix, y Reproducir del centro siempre
  reproduce la playlist del centro aunque hayas seleccionado algo en el Mix.
* **Sin ningún bucle** (modo por defecto): la playlist suena en orden, de arriba hacia abajo (desde la
  primera, o desde la canción en la que hagas doble clic), y al terminar la última **se detiene**.
* Bucles (uno a la vez):
  * **Bucle canción**: la canción que suena se repite.
  * **Bucle lista**: al terminar la última canción vuelve a la primera.
  * **Bucle sistema**: al terminar la playlist sigue con la primera canción de la siguiente playlist, y
    así hasta la última; después vuelve a la primera playlist. Sigue el orden del panel izquierdo.
  La siguiente canción se **precarga** 25 s antes del final para que el cambio sea inmediato. Las
  canciones cuyo archivo no existe se saltan.
* **⋮** al lado derecho de cada canción (también en Reproducción): *Añadir a playlist ▸* (marca ✔
  donde ya está), *Nueva playlist…*, *Quitar de esta playlist*, *Quitar de otra playlist ▸*,
  *Reproducir desde aquí*, *Cargar en deck A/B*, *Mostrar en la carpeta*.
* Añadir canciones o carpetas (con botones o arrastrándolas). Para reordenar, **arrastra** las canciones
  arriba o abajo (o usa ▲▼). También: *Ordenar ▾* (título,
  artista, duración, archivo, invertir, mezclar), *Quitar duplicados*, búsqueda dentro de la lista y
  duración total.
* Los decks muestran de qué playlist viene la canción y el bucle activo (p. ej. «♫ Fiesta · 3/12 · bucle lista»).

### Panel «Mix» (lista temporal)

A la derecha de la pestaña Playlists está el **Mix**: una lista rápida para armar una secuencia
espontánea con canciones de varias playlists, **sin crear una playlist nueva**. No se guarda en la
biblioteca (se vacía al cerrar la app).
* Añadir: **⋮ → ➕ Añadir al Mix** (en Playlists y en Reproducción) o **arrastrando** canciones desde la
  playlist abierta, desde el Explorador de Windows o soltándolas en la posición exacta del Mix.
* Controles propios: **▶ Reproducir** (en su propio deck A o B), **⏮ ⏯ ⏭**, **Bucle canción** y
  **Bucle lista** (independientes de los del centro). No tiene bucle sistema: el Mix es una sola lista.
* Reordenar arrastrando dentro del Mix o con ▲▼; **Quitar**, **Mezclar**, **Vaciar**.
* **Guardar…** lo convierte en una playlist permanente si la secuencia te gustó.
* Las canciones del Mix (y de las playlists) también se pueden arrastrar a una playlist de la izquierda.

### Perilla BROWSE en las dos pestañas

BROWSE y LOAD actúan sobre la pestaña que esté visible:
* **Reproducción**: explorador / playlists / pistas (como antes).
* **Playlists**: girar = moverse en el panel activo; pulsar = entrar en la playlist / volver;
  **SHIFT + pulsar** = pasar de panel (playlists → canciones → Mix); LOAD = cargar la canción
  seleccionada en ese deck, dentro de la cola (también desde el Mix).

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

### Salidas de audio y dispositivos que se conectan

GrabaDeck vigila los dispositivos cada pocos segundos y avisa en la barra inferior:
* **Audífonos en el jack**, parlantes **Bluetooth**, pantallas **HDMI**, tarjetas **USB** y el
  **controlador DJ** aparecen en las listas de salida apenas se conectan, con un ícono según el tipo
  (🎧 audífonos, 🎛 controlador, 🔊 altavoces, 🖥 HDMI, 📶 Bluetooth, 🔌 USB).
* Con **«Predeterminada de Windows»** elegida, si Windows cambia la salida (por ejemplo, al enchufar
  audífonos) los decks pasan a sonar por ahí solos, y las grabaciones toman ese audio.
* «WASAPI», «MME», «DirectSound» y «WDM-KS» no son tipos de audífonos: son vías de Windows para la
  misma salida. La lista muestra una entrada por salida (WASAPI, la recomendada); marca **Todas las
  API** solo si necesitas otra vía.
* En **Playlists**, el botón **🔊** del encabezado muestra por dónde suenan las listas y el Mix, y
  permite cambiarlo sin ir a Reproducción.
* **Memorias USB y discos externos**: aparecen en el explorador de Reproducción al conectarlos; el
  selector **Unidades…** salta directo a ellas.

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
