# Descarga de subtítulos

El script `download-subtitles.py` descarga subtítulos de videos, playlists o canales de YouTube sin descargar el audio ni el video. También intenta convertirlos a formato SRT.

## Requisitos

- Python 3
- `yt-dlp`: instalar con `python3 -m pip install yt-dlp`
- FFmpeg, disponible en el `PATH`, para convertir los subtítulos a SRT

## Uso

Desde la raíz del repositorio:

```bash
python3 script/download-subtitles.py "URL" --output subtitulos --langs "es.*,en.*"
```

Por ejemplo, para descargar subtítulos en español e inglés de un video:

```bash
python3 script/download-subtitles.py "https://www.youtube.com/watch?v=rVjKvdJsnDk" --output subtitulos --langs "es.*,en.*"
```

`--output` es opcional y por defecto usa `subtitulos`. `--langs` también es opcional; por defecto solicita `es.*` y `en.*`. Para pedir todos los idiomas disponibles, usa `--langs all`.

## Convertir videos para Mac y otros sistemas

Requiere Python 3.10+, FFmpeg con libx264 y FFprobe en PATH.

```bash
# MOV con H.264 y AAC, máximo 1920 de ancho y 1080 de alto:
python3 script/convert-videos.py
# Ver la selección sin convertir:
python3 script/convert-videos.py --dry-run
# La misma codificación en MP4 para distribución entre sistemas:
python3 script/convert-videos.py --format mp4 --output MP4-H264
```

Recorre `videos-360/`, incluyendo `sources/`, y guarda los videos únicos en
`MOV/` por defecto. Agrupa por ID de YouTube y prefiere versiones con audio,
luego mayor resolución y tamaño. Sin ID, agrupa únicamente archivos idénticos
mediante SHA-256. Ignora pistas de solo audio y descargas parciales.

Recodifica a H.264 (libx264, CRF 20, preset fast, píxeles yuv420p de 8 bits)
y AAC estéreo a 192 kbps. Conserva los fps y la proporción, sin ampliar;
limita tanto el ancho a 1920 como el alto a 1080, con dimensiones pares.
Por ejemplo, 3840×2048 queda en 1920×1024 y 3840×2160 en 1920×1080.
La recodificación tiene pérdida; los originales se conservan.

La compatibilidad depende del códec además de la extensión. Los MP4 anteriores
contenían VP9/AV1; cambiar únicamente la extensión no los adapta a QuickTime.
MOV con H.264 es un formato admitido por QuickTime:
[documentación de Apple](https://support.apple.com/en-ie/guide/quicktime-player/qtp20e395859/mac).
Para intercambio general se puede usar MP4 con estos mismos códecs.

No reproyecta imágenes mesh/EAC ni garantiza conservar metadatos esféricos.
Valida códecs, formato de píxeles, dimensiones, presencia de audio y duración
antes de publicar cada salida. Repetir el comando omite salidas válidas;
si alguna no coincide, informa un error sin sobrescribirla. Esta validación
inspecciona metadatos; no decodifica todos los fotogramas. Los temporales se
limpian al fallar o interrumpir normalmente. Código de salida 1 con errores,
130 al interrumpir.

`convert-to-mp4.py` conserva el comando anterior y usa ahora esta codificación.
Los antiguos MP4 VP9/AV1 no se sobrescriben: usa otra carpeta de salida.

## Descargar videos de Google Drive de solo visualización

`drive-download.py` descarga desde la URL `videoplayback` de Drive, extrae la
media del formato UMP y une audio y video en un MP4. Ver
[drive-download.md](drive-download.md).

```bash
python3 script/drive-download.py process anatomia.1 --video-url @video.txt --audio-url @audio.txt
```
