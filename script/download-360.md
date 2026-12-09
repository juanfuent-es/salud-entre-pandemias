# Videos 360 equirectangulares

`download-360.py` incluye los seis enlaces solicitados, con los dos primeros
separados y sin los parámetros de seguimiento.

## Instalación

Desde la raíz del repositorio, con Python 3.10 o posterior:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -U 'yt-dlp[default]'
```

Instala también FFmpeg y Deno o Node >=22 en PATH. El script habilita el runtime
disponible. Los desafíos de YouTube requieren un runtime JavaScript y los
solucionadores EJS incluidos en la instalación `yt-dlp[default]`.

## Uso

```bash
# Ver formatos y proyecciones reportadas sin descargar:
.venv/bin/python script/download-360.py --list-formats

# Validar qué formatos seleccionaría:
.venv/bin/python script/download-360.py --simulate

# Descargar los seis videos:
.venv/bin/python script/download-360.py --output videos-360

# Guardar fuentes de cualquier proyección para inspección posterior:
.venv/bin/python script/download-360.py --source

# Descargar un video específico:
.venv/bin/python script/download-360.py 'https://youtu.be/XYrrlbItfPg'

# Si YouTube requiere una sesión autenticada:
.venv/bin/python script/download-360.py --cookies-from-browser firefox
```

## Decisiones y límites

- `--source` usa `bv+ba/b` sin filtro de proyección, guarda en
  `videos-360/sources/` y usa su propio archivo de descargas completadas.
  Conserva las pistas originales con `--keep-video`, además del merge cuando
  hay video y audio separados, porque este puede perder metadatos mesh.
  Necesita espacio adicional. No convierte ni certifica equirectangular.
  No cambia el registro ni los archivos del modo equirectangular.
- Se muestra progreso, ruta final y un mensaje cuando un video se completa
  o ya figura en el archivo de descargas; `--simulate` no descarga.
- Selecciona `bv+ba/b` restringiendo **ambas** alternativas de video a notas de
  proyección `spherical`, `equi` o `equirectangular`. Usa el orden de calidad de
  yt-dlp, sin limitar resolución ni códec. No acepta `equi_threed_top_bottom`,
  EAC o notas ausentes. Esto puede excluir variantes de mayor resolución.
- La selección depende de los metadatos reportados por YouTube/yt-dlp; no es un
  análisis visual de los píxeles. Una proporción 2:1 por sí sola no demuestra
  la proyección. Si no hay una variante identificable, falla para ese video y
  continúa con los demás. Inspecciona las notas con `--list-formats`.
  Si falla la selección, el script muestra automáticamente los formatos
  disponibles para facilitar el diagnóstico; mantiene el progreso en vivo.
- Une y remultiplexa a MKV con FFmpeg sin recodificar. Permite conservar códecs
  como VP9/AV1 y Opus sin forzar H.264/AAC. MKV no es una entrega web universal;
  para Three.js conviene preparar después una copia compatible con los
  navegadores objetivo conservando este archivo como fuente.
- Conserva un `.info.json` por video para inspeccionar los formatos y un
  `archive.txt` para omitir descargas completadas. Reanuda archivos parciales;
  devuelve código 1 si hubo fallos y 130 si se interrumpió. Si borras un video
  completado, elimina también su entrada del archivo para volver a descargarlo.
- La proyección de los píxeles y las etiquetas de reproducción esférica son
  cosas distintas: el remux no garantiza que cada reproductor detecte 360
  automáticamente. En un visor Three.js configura explícitamente el mapeo
  equirectangular; un reproductor VR podría requerir metadatos adicionales.
- No fuerza conversión de EAC: requiere confirmar la proyección y el layout
  mono/estéreo antes de usar el filtro `v360` de FFmpeg. Reproyectar implica
  interpolación y recodificación; cambiar etiquetas no convierte los píxeles.
- Descarga el mejor audio según yt-dlp; no garantiza audio ambisónico ni que
  sus metadatos sobrevivan al remux.

Los formatos disponibles dependen del video, la región y la sesión. Actualiza
yt-dlp si cambia YouTube. El script no instala dependencias automáticamente.
Los videos y JSON generados se ignoran en Git mediante `/videos-360/`.

## Caso de los enlaces incluidos

En la consulta del 3 de noviembre de 2026, `XYrrlbItfPg` ofrecía los formatos
1080s/1440s/2160s con nota `mesh`, sin una variante etiquetada como
equirectangular. El formato 313 era VP9, 3840×2048. El script lo rechaza:
`mesh` requiere interpretar la malla de proyección y no permite asumir que
el filtro `v360=eac:equirect` sea la conversión correcta. Para obtener una
salida equirectangular hace falta el archivo original o una conversión que
interprete esa malla, tras inspeccionar el archivo y sus metadatos.

`NXEdasF57J8` sí ofrecía el formato 401 (AV1, 3840×2048, 60 fps) con nota
`equi`, además de audio 251. Esa línea durante `--simulate` confirma la
selección, no una descarga terminada. En una descarga real, espera a que
FFmpeg complete el remux. Las dimensiones no certifican por sí solas la
proyección ni requieren que se estire o recorte el archivo a 2:1.

En el registro aportado, `c9YRl7Yu-p8`, `G4yaPWhmaM8` y `rG4jSz_2HDY`
también ofrecen variantes de alta resolución `mesh`. `WwRjPP-ANzs` no muestra
una nota de proyección: no es correcto diagnosticarlo como mesh solo por
fallar el filtro. El archivo local descargado de `NXEdasF57J8` fue inspeccionado
con FFprobe y contiene `Spherical Mapping: equirectangular` y estéreo `2D`.

Referencias: [selección de formatos de yt-dlp](https://github.com/yt-dlp/yt-dlp#format-selection),
[projectionType en el extractor](https://github.com/yt-dlp/yt-dlp/blob/master/yt_dlp/extractor/youtube/_video.py),
[runtime JavaScript / EJS](https://github.com/yt-dlp/yt-dlp/wiki/EJS),
[FFmpeg v360](https://ffmpeg.org/ffmpeg-filters.html#v360).
