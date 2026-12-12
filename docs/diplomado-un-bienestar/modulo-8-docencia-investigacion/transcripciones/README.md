# Módulo 8: Bienestar animal en la docencia e investigación

Transcripciones automáticas (faster-whisper large-v3, sin corrección) de los
videos del módulo 8 del diplomado *Un Bienestar, Bienestar Animal Aplicado y
Sostenibilidad*. Cada audio está en su idioma original. Los nombres propios y
términos técnicos pueden tener errores, por ejemplo "Rosalie Bort" en lugar de
Russell y Burch.

> **Versiones editadas:** estos archivos son el texto crudo. Los documentos
> corregidos y referenciados están en [el índice del módulo](../README.md) y los
> resúmenes en [`resumenes/`](../resumenes/).

| Tema | Transcripción | Archivo descargado | Duración |
|---|---|---|---|
| 8.1 Origins of animal experimentation, 1ra parte | `8.1-1 …(EN).txt` | `Bryan Howard History of animal experimentation A.mp4` — **transcrito del propio MP4**, no hay audio separado | 29:33 |
| 8.1 Technology, quality and integrity, 2da parte | `8.1-2 …(EN).txt` | `Bryan Howard Confounding aspects (2).mp4` — **transcrito del propio MP4**, no hay audio separado | 29:21 |
| 8.1, 3ra parte (link titulado "Choice of Model, Husbandry and Protocol"; el video es la charla de regulación de Ekaterina A. B. Rivera) | `8.1-3 …txt` | `audio.8.1.3.m4a` (sí tiene audio separado) + `video.8.1.3.mp4` | 26:54 |
| 8.2 Regulación uso de animales, 1ra parte | **no existe en la plataforma** (su lugar repite otro enlace) | — | — |
| 8.2 Regulación uso de animales, 2da parte | `8.2-2 …txt` | `audio.8.2.2` + `video.8.2.2.mp4` | 17:39 |
| 8.3 Aplicación del principio de las 3R | `8.3 …txt` | `audio.8.3` | 1:02:46 |
| 8.4 Aplicación de principios de BA en investigación | `8.4 …txt` | `audio.8.4` | 1:07:28 |
| 8.5 Alternativas al uso de animales en prácticas de fisiología | `8.5 …txt` | `audio.8.5` | 37:31 |
| 8.6 Métodos alternativos a docencia. Técnicas quirúrgicas | `8.6 …txt` | `audio.8.6` | 27:33 |
| 8.7 Alternativas al uso de animales en la investigación y en la industria | `8.7 …txt` | `audio.8.7` | 1:48:54 |
| 8.8 Meta análisis, 1ra parte | `8.8-1 …txt` | `audio.8.9.1` | 11:14 |
| 8.8 Meta análisis, 2da parte | `8.8-2 …txt` | `audio.8.9` (= `audio.8.9.2`, duplicado) | 16:00 |
| 8.8 Meta análisis, 3ra parte | `8.8-3 …txt` | `audio.8.9.3` | 14:45 |
| 8.9 Sostenibilidad en animales de laboratorio | `8.9 …txt` | `audio.8.9.4` | 28:01 |

La asignación se verificó con el contenido de cada transcripción: cómo empieza,
cómo termina y los temas que trata. Cada par audio/video se comprobó con el
identificador interno de la pista y con la duración.

**Validado abriendo los videos.** Las dos primeras partes del 8.1 no tienen
archivo de audio: se transcribieron directamente de los MP4, y están en inglés.
Se comprobó por md5 que los videos revisados uno por uno
(`extraidos/check-8.1.1.mp4` y `check-8.1.2.mp4`) son **byte a byte idénticos**
a los dos MP4 de Bryan Howard que se transcribieron:

| Video revisado | md5 | Coincide con |
|---|---|---|
| `check-8.1.1.mp4` | `c7a33cbe…` | `Bryan Howard History of animal experimentation A.mp4` |
| `check-8.1.2.mp4` | `45adcfbd…` | `Bryan Howard Confounding aspects (2).mp4` |

El 8.1.3 sí tiene audio propio (`audio.8.1.3.m4a`), y su video
(`video.8.1.3.mp4` = `extraidos/8.1.3.mp4`, md5 `274d973e…`) es la charla de
Ekaterina.

Notas sobre `drive_downloads/`:

- `video.8.2.2` es idéntico a `video.8.1.3`. El video correcto de 8.2.2 es `video.8.2.2.mp4`.
- `audio/video.8.9` y `audio/video.8.9.2` son el mismo archivo descargado dos veces.
- "Confounding aspects" se asignó a la 2da parte de 8.1 porque así se descargó
  (`faltantes/8.1.2.mp4`, segundo link de la lista).
- **Cuidado con `extraidos/8.2.2.mp4`: está mal nombrado.** Su md5 (`45adcfbd…`)
  es el del video de Bryan Howard de la 2da parte del 8.1, no el del 8.2. Si lo
  abres esperando el 8.2 vas a ver la charla en inglés. El video del 8.2 es
  `video.8.2.2-mp4.mp4` y su audio es `audio.8.2.2`.
- `extraidos/faltantes/8.1.1.mp4` y `8.1.2.mp4` también son copias exactas de los
  dos MP4 de Bryan Howard.
- Los títulos de la plataforma no describen bien los videos, pero el **orden de
  los links sí es correcto** y es el que se siguió. El link 3, titulado
  "8.1 Choice of Model… 3ra parte", reproduce la charla de regulación de
  Ekaterina A. B. Rivera (verificado al abrirlo): ese es el 8.1.3, y su
  transcripción es `8.1-3 …txt`.
- **El listado tiene un enlace repetido.** Son 14 títulos pero 13 videos
  distintos: dos entradas sirven el mismo archivo. `audio.8.9` y `audio.8.9.2`
  pesan distinto como descarga (el envoltorio UMP cambia en cada petición) pero
  al desenvolverlos son el mismo audio, md5 `1415c924…`: la 2da parte de
  meta-análisis. Los 13 enlaces recogidos son todos distintos entre sí, así que
  la entrada que repite es la que no se alcanzó a recoger. **Por descarte, la
  1ra parte del 8.2** — inferencia, no verificación directa.
- **Falta la 1ra parte del 8.2, y falta en la plataforma.** El audio que
  tenemos abre diciendo "bienvenidos a la segunda sesión de regulación del uso
  de animales de laboratorio… continuaremos hablando", así que esa primera
  sesión existe. Pero **no está adjunta**: al revisar los enlaces uno por uno,
  antes del 8.2 segunda parte está la charla de Ekaterina (el 8.1.3) y de ahí
  se pasa directo a la continuación. No es un fallo de descarga ni de
  extracción: el material no está publicado. Se reportó como error al
  diplomado, junto con el enlace repetido.
