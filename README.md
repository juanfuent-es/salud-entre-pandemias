# video-kit

Herramientas locales para bajar y procesar video. Incluye una interfaz web que
corre en tu máquina: pegas un link, te dice si se puede descargar, y ves el
avance hasta que el archivo queda listo.

- **YouTube y más de mil sitios** (con yt-dlp): video MP4 compatible, máxima
  calidad en MKV, solo audio o subtítulos SRT. Las playlists se muestran como
  lista.
- **Google Drive de solo visualización**: a partir de las URLs `videoplayback`,
  descarga el video y el audio, quita el envoltorio UMP y los une en un MP4.

Todo corre en local a propósito. Drive firma las URLs para tu IP y YouTube
bloquea las IPs de servidores en la nube, así que en un servicio como Vercel
las descargas no funcionarían.

## Instalación (una vez)

Requisitos: Python 3.10+, FFmpeg, curl y Node 22+ o Deno. YouTube necesita un
runtime de JavaScript para resolver sus desafíos.

```bash
sudo apt install ffmpeg curl          # si faltan
python3 -m venv .venv
.venv/bin/pip install -U -r requirements.txt
```

## Uso

```bash
.venv/bin/python script/video-kit.py
```

Abre <http://127.0.0.1:8740> en tu navegador. En WSL también funciona desde
el navegador de Windows.

1. Pega un link. Se analiza solo y muestra si **se puede descargar** o **no se
   puede descargar**, con el motivo.
2. Elige qué bajar y pulsa **Descargar**.
3. En *Descargas* ves los estados **En cola → Descargando (%, velocidad,
   tiempo restante) → Procesando → Listo**, y puedes cancelar.
4. El archivo queda en `downloads/` y aparece en *Biblioteca*, donde puedes
   verlo, bajarlo o borrarlo.

Opciones:

```bash
.venv/bin/python script/video-kit.py --port 9000 --downloads ~/Videos --workers 3
.venv/bin/python script/video-kit.py --cookies cookies.txt   # videos con restricción de edad o "no eres un bot"
```

Atajo: `http://127.0.0.1:8740/?url=<link>` abre video-kit con ese link ya
analizado.

### Drive de solo visualización

1. Abre el video en Drive con DevTools (F12) → **Network** y filtra por
   `videoplayback`.
2. Reproduce unos segundos y copia una URL con `mime=video/mp4` y otra con
   `mime=audio/mp4`.
3. Pega la primera en video-kit. Te pide la segunda; luego pulsa **Descargar y unir**.
4. Si falla con **403** (la URL quedó firmada para la IP del navegador), abre
   *¿Falló con 403?*. Baja las dos pistas con los botones y arrastra los
   archivos descargados a video-kit, que detecta cuál es el video y cuál el audio.

Las URLs caducan en unas horas.

### Actualizar yt-dlp

Cuando YouTube cambia algo, lo primero es actualizar:

```bash
.venv/bin/pip install -U "yt-dlp[default]"
```

## Seguridad

El servidor solo escucha en `127.0.0.1`. Rechaza peticiones de otros orígenes,
para que otra página abierta en tu navegador no pueda lanzar descargas en tu
máquina. No lo expongas a la red.

## Herramientas de línea de comandos

| Script | Para qué | Documentación |
|---|---|---|
| `script/video-kit.py` | La interfaz local | este README |
| `script/drive-download.py` | Drive desde la terminal: `process`, `download`, `inspect`, `repair`, `mux`, `serve` | [script/drive-download.md](script/drive-download.md) |
| `script/download-subtitles.py` | Subtítulos de videos, playlists o canales | [script/readme.md](script/readme.md) |
| `script/download-360.py` | Videos 360 equirectangulares | [script/download-360.md](script/download-360.md) |
| `script/convert-videos.py` | Convertir a MOV/MP4 H.264 para QuickTime | [script/readme.md](script/readme.md) |
| `script/extract-audio.sh` | Extraer audio con ffmpeg | — |

## Estructura

```
script/video-kit.py         arranque de la interfaz
script/video_kit/
  config.py                 variables (puerto, carpeta, idiomas de subtítulos, Drive…)
  server.py                 API local + seguridad de origen
  jobs.py                   cola de trabajos y estados
  ytdlp.py                  YouTube y otros sitios (análisis + descarga)
  drive.py                  Drive (usa script/drive_download)
  static/                   interfaz: index.html, app.js, style.css
script/drive_download/      librería de Drive (clases reutilizables)
docs/                       apuntes de consulta (ver docs/README.md)
downloads/                  descargas (ignorada por Git)
```

## Apuntes de consulta

Lo que se produce con estas herramientas está en [`docs/`](docs/README.md):
**Material de consulta: veterinaria y Una Salud**, con los apuntes de un
diplomado de bienestar animal y de los seminarios de pandemias y alimentación
sostenible, en documento, resumen y transcripción.

Úsalo solo con material que tengas derecho a descargar.
