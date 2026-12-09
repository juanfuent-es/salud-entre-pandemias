# Descarga de videos de Google Drive (solo visualización)

`drive-download.py` descarga videos de Drive que solo se pueden ver en línea,
a partir de la URL `videoplayback` que usa el reproductor. Luego los repara y
une el audio con el video sin recodificar.

Es una copia refactorizada de `~/ofidio`, organizada en clases. Los scripts
originales de ese repositorio no se modificaron. Este código no incluye
ninguna URL firmada.

## Requisitos

- Python 3.10+
- FFmpeg y FFprobe en el `PATH`
- `curl` (si falta, usa `urllib`, pero entonces no puede forzar IPv4/IPv6)

No usa dependencias de pip.

## Por qué no basta con renombrar

Drive entrega el video y el audio por separado, y casi siempre envueltos en
**UMP** (`ump=1`): un contenedor de partes cuyo interior es el MP4 real. Si
cambias la extensión a `.mp4`, el archivo no se reproduce. El flujo es:

```
URL video ─┐                        ┌─ video.X-only.mp4 ─────────────┐
           ├─ crudos (video.X,      │                                ├─ X.mp4
URL audio ─┘   audio.X) ─ reparar ──┴─ audio.X-extracted.m4a ─ remux ┘
```

## 1. Conseguir las URLs

1. Abre el video en Drive, con DevTools → **Network**, y filtra por `videoplayback`.
2. Reproduce unos segundos. Aparecen peticiones con `mime=video/mp4` y con
   `mime=audio/mp4`; copia una de cada una (clic derecho → *Copy URL*).
3. Guárdalas en dos archivos, por ejemplo `video.txt` y `audio.txt`. Así evitas
   problemas con los `&` en la terminal y no quedan en el historial.

Las URLs **expiran** (`expire=`, unas horas) y están **firmadas para tu IP**
(`ip=`). Revísalas con:

```bash
python3 script/drive-download.py diagnose @video.txt
```

## 2. Caso completo en un comando

```bash
python3 script/drive-download.py process anatomia.1 \
  --video-url @video.txt --audio-url @audio.txt
```

Esto deja en `drive-downloads/` (ignorado por Git) los crudos, los intermedios
y `anatomia.1.mp4` (el final). Valida que el video tenga H.264 y el audio AAC,
y que sus duraciones coincidan.

- Si un crudo ya existe, no se vuelve a descargar: puedes repetir el comando
  después de un fallo.
- Si el final ya existe, el comando falla salvo que pases `--overwrite`.
- `--clean` borra los intermedios y conserva los crudos y el final.

### Si curl recibe 403: descargar desde el navegador

Pasa cuando la URL quedó firmada para una IP distinta a la que usa la terminal.
Por ejemplo, el navegador de Windows sale por IPv6 y WSL por IPv4.

```bash
python3 script/drive-download.py serve --url @video.txt
# abre http://127.0.0.1:8765 en el MISMO navegador → "Descargar completo"
```

La descarga queda en la carpeta de Descargas del navegador; en WSL es
`/mnt/c/Users/<usuario>/Downloads/`. Repite con la URL de audio y luego:

```bash
python3 script/drive-download.py process anatomia.1 \
  --video-raw "/mnt/c/Users/<usuario>/Downloads/videoplayback (1)" \
  --audio-raw "/mnt/c/Users/<usuario>/Downloads/videoplayback"
```

Otra opción es copiar los crudos a `drive-downloads/` como `video.anatomia.1` y
`audio.anatomia.1`, y correr solo `process anatomia.1`. Si los pasas al revés,
el script lo detecta y avisa.

## Subcomandos sueltos

Cada paso del flujo se puede correr por separado.

| Subcomando | Qué hace |
|---|---|
| `diagnose URL` | Muestra mime, itag, clen, IP firmada y expiración |
| `download URL -o F` | Descarga: `--mode chunks` (por defecto: partes en paralelo, reanudable), `full` o `as-is`; `--range A-B` |
| `inspect F [--json]` | Detecta UMP, MP4 envuelto o limpio, y si es audio o video |
| `repair F [-o OUT]` | Extrae la media del UMP o reconstruye el MP4 (el original queda intacto) |
| `rename F` | Renombra con la extensión detectada |
| `mux --video V --audio A -o OUT` | Une sin recodificar; sin `--video/--audio` elige automáticamente en `--dir` (`--dry-run` para ver la selección) |
| `serve` | Página local para descargar desde el navegador |

Equivalencias con `ofidio`: `script.py` y `download_video_parts.sh` corresponden
a `download`; `detect_download_type.py` a `inspect`, `repair` y `rename`;
`mux_best_media.py` a `mux`; `browser_video_server.py` a `serve`; y `test.md`
a `process`.

`URL` puede ser la URL entre comillas o `@archivo.txt`.

## Configuración

Todas las variables están en
[`drive_download/config.py`](drive_download/config.py) (`DriveDownloadConfig`).
Se cambian de tres formas; cada una tiene prioridad sobre la anterior:

1. Editando los valores por defecto de ese archivo.
2. Con un JSON que tenga solo las claves que cambian: `--config mi-config.json`.
3. Con opciones de la línea de comandos: `--work-dir`, `-j/--jobs`,
   `-s/--chunk-size`, `-4/-6`, `--backend`, `--mode`, `--header`, etc.

```json
{
  "work_dir": "videos-drive",
  "jobs": 8,
  "ip_version": "6",
  "max_duration_diff": 5,
  "naming": { "final": "curso-{name}.mp4" }
}
```

| Grupo | Variables |
|---|---|
| Descarga | `download_mode`, `backend`, `ip_version`, `chunk_size`, `jobs`, `retries`, `timeout`, `preflight`, `keep_parts`, `headers` |
| Reparación | `sample_size`, `max_recoverable_gap`, `skip_sidx`, `check_growing` |
| Unión | `max_duration_diff`, `faststart` |
| Flujo | `work_dir`, `overwrite`, `keep_intermediates`, `naming` (plantillas con `{name}`) |
| Navegador | `server_host`, `server_port`, `browser_filename`, `browser_jobs` |

## Uso desde Python

```python
import sys; sys.path.insert(0, "script")
from pathlib import Path
from drive_download import DriveDownloadConfig, DriveVideoPipeline, SignedUrl

config = DriveDownloadConfig(work_dir=Path("drive-downloads"), jobs=8)
pipeline = DriveVideoPipeline(config)

for name in ["5.1", "5.2"]:
    pipeline.process(
        name,
        video_url=SignedUrl.from_arg(f"@urls/{name}.video.txt"),
        audio_url=SignedUrl.from_arg(f"@urls/{name}.audio.txt"),
    )
```

Clases disponibles: `SignedUrl`, `SignedUrlDownloader`, `MediaInspector`,
`MediaMuxer`, `DriveVideoPipeline` y `BrowserDownloadServer`. Cada una recibe
un `DriveDownloadConfig`.

## Estructura

```
script/drive-download.py        punto de entrada (CLI)
script/drive_download/
  config.py      variables (DriveDownloadConfig, NamingScheme)
  signed_url.py  SignedUrl: parámetros, range, expiración, IP
  downloader.py  SignedUrlDownloader: chunks / full / as-is con curl o urllib
  inspector.py   MediaInspector: detección UMP/MP4 y reparación
  muxer.py       MediaMuxer: ffprobe, selección y ffmpeg -c copy
  pipeline.py    DriveVideoPipeline: el flujo completo
  server.py      BrowserDownloadServer + static/ (index.html, script.js, style.css)
  cli.py         subcomandos
```

## Límites

- Depende del formato que Drive use hoy (UMP, itags 134/140, etc.); si Google
  lo cambia, el inspector puede dejar de reconocerlo. En ese caso,
  `inspect --json` muestra qué encontró.
- La descarga por partes desde el navegador ("Intentar partes") solo funciona
  si Google permite CORS; "Descargar completo" no lo necesita.
- Úsalo solo con material al que tengas acceso legítimo.
