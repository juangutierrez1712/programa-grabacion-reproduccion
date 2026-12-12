# Detección automática del fin de una canción

El problema no tiene una solución perfecta solo con audio: un silencio puede ser el final o una
pausa intencional, y dos canciones sin pausa entre ellas suenan como una sola. Por eso el
detector (`grabadeck/recording/detector.py`) **combina tres señales** y cada una cubre el punto
débil de la otra.

## 1. Energía del audio (siempre activa)

El audio se divide en bloques de 50 ms y se calcula su nivel en dBFS.

* **Inicio**: la canción empieza cuando hay ≥ 0,3 s seguidos por encima del umbral
  (se deja 0,1 s de margen antes). El silencio previo a pulsar *play* se recorta.
* **Umbral adaptativo**: si antes de empezar hay ruido de fondo constante, el umbral sube
  hasta 6 dB por encima de ese ruido (máximo +12 dB sobre el valor configurado).
* **Fin por silencio**: silencio continuo ≥ *Silencio para cortar* (2 s por defecto) **y**
  canción ≥ *Duración mínima* (30 s). El corte se hace 0,3 s después del último sonido para no
  perder colas de reverb.
* **Fragmentos**: si el trozo antes del silencio dura menos que la duración mínima (típico al
  pulsar GRABAR al final de otra canción), se guarda aparte marcado como *fragmento* y la
  grabación sigue con la canción siguiente.

## 2. Metadatos de Windows (SMTC)

Windows expone "lo que está sonando" (System Media Transport Controls). La app lo consulta 4
veces por segundo (`media_session.py`):

* **Cambio de título** → la canción terminó, haya o no silencio. Como el aviso llega con algo de
  retraso, el corte se busca en el **mínimo de energía** dentro de una ventana de 4 s antes y
  0,6 s después del aviso. Si en ese punto hay silencio, se corta al inicio del silencio; si no
  (lista *gapless*), se corta justo ahí y la siguiente canción empieza en la muestra siguiente.
* **Tiempo restante** → si el reproductor dice que a la pista le quedan más de 3 s, un silencio
  se considera **intencional** y no se corta. Como red de seguridad (p. ej. pausaste el reproductor
  sin cambiar de canción), se corta igual tras *Silencio intencional máx.* (12 s).

Reproductores que normalmente publican esta información: Spotify, Chrome/Edge (YouTube, SoundCloud,
YouTube Music), Firefox, Reproductor multimedia de Windows, Deezer, Tidal, Apple Music para
Windows. Algunos navegadores no publican la duración; en ese caso solo se usa el cambio de título.

## 3. Caída brusca de energía (opcional, experimental)

Para listas *gapless* **sin** metadatos: una caída de ≥ 24 dB respecto al volumen típico de la
canción durante ≥ 0,25 s seguida de la vuelta del audio se toma como transición. Puede cortar en
"breaks" dramáticos, por eso está apagada por defecto.

## Ajustes recomendados

| Música | Ajustes |
|---|---|
| Pop/rock/urbano desde Spotify/YouTube | Por defecto |
| Clásica, jazz, bandas sonoras (pausas largas) sin metadatos | *Silencio para cortar* 4–6 s, *Duración mínima* 60 s |
| Mixes de DJ / álbumes continuos | Graba con DETENER manual; los metadatos cortarán donde cambie el título |
| Fuente con ruido (vinilo, entrada analógica) | *Umbral de silencio* −40 a −45 dBFS |

## Dónde mejorar si hiciera falta

* **Huella acústica** (Chromaprint/AcoustID) para reconocer la canción cuando no hay metadatos.
* **Detección de "novedad"** espectral (cambio de tonalidad/tempo) para transiciones sin silencio.
* Ambas son más pesadas y propensas a error; la combinación actual resuelve los casos comunes.

## Detalle técnico: silencio en WASAPI loopback

Cuando no suena nada, Windows deja de entregar paquetes de loopback: sin cuidado, los silencios
"desaparecerían" de la grabación y el detector no los vería. `capture.py` reproduce silencio digital
en el mismo dispositivo (keep-alive) para que el flujo no se detenga y, si eso falla, rellena con
ceros los huecos de más de 0,5 s medidos con el reloj.
