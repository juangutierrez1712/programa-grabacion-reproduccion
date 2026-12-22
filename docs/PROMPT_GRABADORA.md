# Prompt para crear la grabadora (programa independiente)

> Copia todo lo que está debajo de la línea en un chat nuevo de Claude y **adjunta el archivo
> `GrabaDeck-v0.5.3.zip`** (la última versión que tenía la grabadora). Cambia `[NOMBRE]` por el nombre
> que quieras para el programa (por ejemplo «GrabaDeck Recorder»).

---

Necesito que desarrolles **[NOMBRE]**, una aplicación de escritorio **para Windows 10/11 (64 bits)** en
**Python 3.12 + PySide6 (Qt)** que **grabe únicamente el audio del sistema**, sin pérdida de calidad, y
que **detecte sola el final de cada canción** para detener la grabación. Es para un cliente músico/DJ
que a veces graba con su portátil solo y otras veces con un controlador **Pioneer DDJ-400** (de
rekordbox) conectado por USB. Todo el programa (textos, botones, mensajes, documentación) debe estar
**en español**.

Adjunto `GrabaDeck-v0.5.3.zip`: es un programa anterior que **incluía esta grabadora como una pestaña**
(carpeta `grabadeck/recording/` y `grabadeck/ui/record_tab.py`, más `theme.py`, `icons.py`,
`file_dialogs.py`, `widgets.py` y `main.py`). Úsalo como referencia y reutiliza lo que sirva, pero la
grabadora ahora debe ser un **programa independiente**, sin la parte de reproducción, playlists ni MIDI.
Antes de escribir código, lee esos archivos y `docs/CONTEXTO_PARA_NUEVO_CHAT.md`.

## 1. Captura del audio del sistema

* Captura con **WASAPI loopback** (PyAudioWPatch), en el formato nativo del mezclador de Windows
  (normalmente float 32 bits a 48 kHz), **sin remuestrear**. La sesión se escribe directamente a disco
  en crudo float32 (cada canción es un rango de muestras dentro de ese archivo).
* **Selector «Grabar lo que suena por:»**, con:
  * **«⟳ Salida predeterminada de Windows (ahora: …)»**, la opción recomendada. Se resuelve **en el
    momento de pulsar GRABAR**, así funciona igual con el portátil solo, con audífonos en el jack o
    con el controlador conectado.
  * Una entrada **por cada salida activa** (no repetir la misma salida por MME/DirectSound/WDM-KS),
    con un ícono según el tipo, deducido del nombre: 🎧 audífonos («Headphones», «Auriculares»…),
    🎛 controlador DJ («DDJ», «Pioneer»…), 🔊 altavoces, 🖥 HDMI, 📶 Bluetooth, 🔌 USB. Mostrar Hz y canales.
  * En dispositivos de **4 canales** (como el DDJ-400: 1-2 = MASTER, 3-4 = AUDÍFONOS), un selector
    **Canales** para grabar solo un par; por defecto **1-2 (MASTER)**. Nunca mezclar los 4 canales.
  * Debajo, siempre visible: «Se grabará: 🎛 Línea (2- DDJ-400) · 44100 Hz · canales 1-2 · float 32 bits».
* **Detección automática de dispositivos** (cada ~3 s): al conectar o desconectar audífonos, el
  controlador, HDMI, Bluetooth, etc., la lista se actualiza sola y se avisa en la barra de estado. Si la
  salida elegida desaparece, volver a «Predeterminada». **Detectarlo leyendo el registro de Windows**
  (`HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render`: `DeviceState`=1 activo,
  nombre en `Properties`, predeterminada = `Role:0` más reciente). Ver `device_watcher.py` en la
  versión de reproducción. **No** consultar PortAudio en bucle: inicializarlo para "listar" despierta
  los dispositivos y causó cortes y cierres.
* **Mantener el flujo vivo en silencio**: WASAPI loopback deja de entregar audio cuando nada suena.
  Reproducir silencio en el mismo dispositivo («keep-alive»), abriéndolo con **el número de canales
  del propio dispositivo** (antes falló con «Invalid number of channels» al forzar 2). Si el keep-alive
  no se puede abrir, rellenar con ceros los huecos de más de 0,5 s medidos con el reloj.
* **Avisos durante la grabación**:
  * Si tras 8 s no llega audio por esa salida: «⚠ No llega audio por «X». ¿La música suena por esa salida?».
  * Si el dispositivo se desconecta (con keep-alive, 3 s sin datos), detener la grabación, **conservar lo
    grabado** y explicarlo con un aviso claro, no con un error genérico.

## 2. Detección automática del final de la canción

El usuario inicia la grabación a mano. El programa la detiene solo al terminar la canción. **Siempre**
debe existir un botón **DETENER** para cortar antes. El detector debe ser **puro** (sin E/S) y tener
pruebas con audio sintético (`tests/`). Combina estas señales, porque ninguna sola es fiable:

1. **Silencio sostenido**: nivel por debajo del umbral (−50 dBFS por defecto, con piso de ruido
   adaptativo: si antes de la música hay ruido constante, el umbral sube hasta +12 dB) durante
   **2 s**, y la canción ya dura al menos **30 s**. El corte se hace 0,3 s después del último sonido.
2. **Metadatos de Windows (SMTC, pywinrt)**: título, artista y línea de tiempo que publican Spotify,
   YouTube en el navegador, etc.
   * **Cambio de título** (listas sin pausa, *gapless*): cortar en el **mínimo de energía** dentro de
     una ventana de 4 s antes y 0,6 s después del aviso.
   * **Tiempo restante**: si el reproductor dice que a la pista le quedan más de 3 s, el silencio es
     **intencional** y no se corta, salvo que dure más de **12 s** (límite de seguridad).
3. **Transiciones casi sin silencio** (opcional, apagado por defecto): una caída de ≥24 dB respecto al
   volumen típico de la canción durante ≥0,25 s seguida del regreso del audio.

Además:
* Si al pulsar GRABAR ya sonaba el final de otra canción, ese trozo (más corto que la duración
  mínima) se guarda como **«fragmento»** y la grabación continúa con la canción siguiente.
* Casilla **«Seguir grabando (un archivo por canción)»**: en vez de detenerse, cada canción queda por
  separado. Casilla **«Recortar silencio al inicio y al final»** (activada por defecto).
* Todos los parámetros deben poder ajustarse en pantalla: umbral, silencio para cortar, duración
  mínima, silencio intencional máximo, uso de metadatos y transiciones cortas.
* La canción queda nombrada «Artista - Título» con los metadatos, si existen.

## 3. Nivel y ganancia (como el medidor de Audacity)

* Medidor estéreo L/R con **escala en dBFS de −60 a 0** (marcas cada 6 dB), marca de **pico
  retenido**, línea del umbral de silencio, verde, luego amarillo cerca de −6 dB y rojo en 0 dB.
* Lectura numérica del **pico** de cada canal y del **máximo** alcanzado (amarillo desde −3 dB, rojo
  en 0 dB). Indicador **CLIP** que se enciende en rojo si se llega a 0 dBFS; clic para reiniciarlo.
* **Ganancia de −24 a +12 dB** (control deslizante y campo numérico). **Siempre empieza en −12 dB**
  al abrir el programa (lo pidió el cliente); botón **«−12 dB»** para volver a ese valor. Se aplica en
  float 32 bits, se puede mover durante la grabación (con una rampa para que no se oiga un clic) y
  **el detector analiza la señal original**, así la ganancia no cambia cuándo corta.
* **«👂 Monitorear»**: ver el nivel sin grabar. **«Ajustar al máximo»**: calcular la ganancia para
  que el pico medido quede en −1 dBFS.

## 4. Lista de grabaciones y guardado

* **Cada intento de grabación queda en la lista**, aunque no se haya detectado ninguna canción
  (aparece como «Sin canción detectada»), para que el usuario decida si la guarda o la descarta.
* Columnas: canción, duración, motivo del corte (silencio, cambio de pista, detenido a mano,
  fragmento, dispositivo desconectado, recuperada) y acciones. Doble clic para renombrar
  («Artista - Título»).
* En cada fila, botones que **deben funcionar**: **Guardar como…**, **📂 Mostrar en la carpeta**
  (Explorador con el archivo seleccionado), **▶ Escuchar** y **✕ Descartar** (pedir confirmación si no
  se guardó). Ojo: en Qt, una `lambda x=valor:` conectada a `clicked` recibe el booleano `checked` en
  `x` y el botón «no hace nada». Usar siempre `lambda *_, x=valor:`.
* Un botón grande **«💾 GUARDAR COMO…»** junto a GRABAR y DETENER, que se ilumina en verde mientras
  haya una grabación terminada sin guardar (guarda la seleccionada o la última).
* **«Guardar como» propone MP3 por defecto** (320 kbps, LAME, con etiquetas ID3) y deja **WAV** como
  segunda opción (32 bits float idéntico a la captura, 24 o 16 bits). El nombre propuesto es el de la
  canción con la extensión correcta. Si el usuario no escribe extensión, usar el tipo elegido.
* Opción **«Guardar sin preguntar al terminar»**, con formato (MP3 por defecto) y carpeta.
* El MP3 debe hacer *downmix* a estéreo si hiciera falta y remuestrear a 48 kHz solo si la frecuencia
  no es válida para MP3.

## 5. Que nunca se cierre ni pierda grabaciones

* **Recuperación**: la sesión se escribe a disco mientras se graba, y cada canción detectada se anota
  al momento en un `.json` junto al audio (escritura atómica). Al abrir el programa, si quedaron
  grabaciones sin guardar por un cierre inesperado, preguntar **«Recuperar grabaciones»** y
  mostrarlas en la lista, incluido lo que se estaba grabando en ese instante.
* Al cerrar normalmente con grabaciones sin guardar, pedir confirmación.
* Registro de cierres con `faulthandler` y `sys.excepthook` en `%APPDATA%\[NOMBRE]\crash.log`.
* **PortAudio no admite usarse desde dos hilos a la vez** (un fallo así cerraba el programa sin
  mensaje al pulsar GRABAR): todo acceso a PyAudioWPatch (iniciar, consultar, abrir, cerrar) va
  detrás de un candado.
* Ventanas de archivo **de Qt, no las nativas de Windows** (`Qt.AA_DontUseNativeDialogs`): la nativa
  carga extensiones del Explorador (OneDrive, antivirus) dentro del programa y una de ellas lo cerró
  al guardar. Esas ventanas deben estar **en español** (cargar `qtbase_es.qm` e incluirlo en el
  ejecutable), con **flechas de navegación blancas** (atrás, adelante, carpeta superior; íconos
  dibujados) y deben **recordar la última carpeta** usada para guardar.
* Exportar en un hilo aparte, atrapando cualquier error y mostrándolo, sin cerrar el programa.

## 6. Interfaz

* Tema **oscuro** con buen contraste. Paleta oscura para toda la aplicación (menús, diálogos y textos
  de ayuda **no** pueden quedar con fondo claro y letra clara).
* **Íconos dibujados por el programa** (blancos, y verdes cuando están activos), **no emojis** dentro
  de los botones: en Windows los emojis se ven como cuadritos azules pequeños y el cliente se quejó.
* Botones grandes: **● GRABAR** (rojo, se ilumina al grabar), **■ DETENER**, **💾 GUARDAR COMO…**.
* Estado claro: «Esperando audio… (dale play a tu música)», «Grabando canción · 2:31», «Silencio
  detectado: 1,2 s / 2,0 s», «Entre canciones», lo que suena según Windows y el tiempo restante.
* La ventana **debe caber en un portátil de 1366×728**: textos largos recortables (no deben ensanchar
  la ventana), barras de botones en varias filas si hace falta, pestañas o columnas dentro de un área
  con desplazamiento, y tamaño inicial según la pantalla. Comprueba el tamaño mínimo después de
  agregar elementos.
* Botón **«🧪 Probar con archivo…»** que simula la captura con un archivo de audio (1x, 4x o 10x),
  para probar la detección sin reproducir música. **No** debe estar mezclado con los dispositivos
  (antes, al quedar seleccionado por error, GRABAR abría el explorador de archivos).

## 7. Ícono, ejecutable e instalador

* Logo propio (dibujado con cairo, como el de GrabaDeck pero con identidad de grabadora, con el punto
  rojo de REC), en `assets/` como `.ico` y PNG de 16 a 512 px.
* **Ícono en la barra de tareas**: cargar el ícono de la ventana desde **PNG** (el `.ico` necesita un
  complemento que puede faltar en el ejecutable) y usar un **AppUserModelID propio**
  (`SetCurrentProcessExplicitAppUserModelID`), el mismo que se ponga en los accesos directos del
  instalador (`AppUserModelID:` en la sección `[Icons]` de Inno Setup).
* `run.bat` (crea `.venv` con `py -3.12` e instala dependencias), `build_exe.bat` (PyInstaller,
  `--windowed`, con ícono, assets y traducción), `build_installer.bat` + `installer.iss` (Inno Setup 6,
  español, acceso en el menú Inicio y opcional en el escritorio, desinstalador). Usar un **AppId nuevo**,
  distinto del de GrabaDeck, para que ambos programas puedan convivir instalados.
* `requirements.txt`: PySide6, numpy, soundfile, soxr, lameenc, mutagen, PyAudioWPatch (win32) y
  winrt-Windows.Media.Control / winrt-runtime / winrt-Windows.Foundation (win32). `pytest` y
  `pyinstaller` en `requirements-dev.txt`. Archivos `.bat` solo con caracteres ASCII y fin de línea CRLF.
* `README.md` en español (instalación, uso, ajustes de la detección, recuperación, cómo generar el
  instalador) y `docs/CONTEXTO_PARA_NUEVO_CHAT.md` con la arquitectura y las reglas aprendidas.

## 8. Cómo quiero que trabajes

* Antes de entregar, **prueba** lo que se pueda sin Windows: pytest del detector; interfaz con
  `QT_QPA_PLATFORM=offscreen`, captura simulada desde archivo, dispositivos falsos (portátil solo,
  con audífonos, con DDJ-400 de 4 canales a 44,1 kHz, desconexión a mitad de grabación), guardado,
  recuperación tras un cierre y tamaño de ventana en 1366×728. Mira capturas de pantalla.
* Dime con claridad qué **no** pudiste probar (captura WASAPI real, metadatos de Spotify, el DDJ real).
* Entrégame un **.zip sin carpeta exterior** (para extraerlo en la raíz de mi repositorio) y los
  comandos de git para subirlo. Lleva la versión en el código, el README y el instalador.
