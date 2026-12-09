"""Línea de comandos: ``python3 script/drive-download.py <subcomando> ...``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import DriveDownloadConfig
from .downloader import SignedUrlDownloader
from .errors import DriveDownloadError
from .inspector import MediaInspector
from .muxer import MediaMuxer
from .pipeline import DriveVideoPipeline
from .server import BrowserDownloadServer
from .signed_url import SignedUrl

URL_HELP = "URL firmada entre comillas, o @archivo.txt con la URL dentro."


def _common_options() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    group = common.add_argument_group("configuración (sobrescribe config.py y --config)")
    group.add_argument("--config", type=Path, help="JSON con variables de DriveDownloadConfig.")
    group.add_argument("--work-dir", type=Path, help="Carpeta de trabajo. Default: drive-downloads")
    group.add_argument("--overwrite", action="store_true", default=None, help="Permite sobrescribir salidas.")
    group.add_argument("--force", action="store_true", help="Repara/renombra aunque el archivo siga creciendo.")
    return common


def _download_options() -> argparse.ArgumentParser:
    options = argparse.ArgumentParser(add_help=False)
    group = options.add_argument_group("descarga")
    group.add_argument("--mode", dest="download_mode", choices=["chunks", "full", "as-is"])
    group.add_argument("--backend", choices=["curl", "urllib"])
    group.add_argument("--ip-version", choices=["auto", "4", "6", "any"])
    group.add_argument("-4", "--ipv4", dest="ip_version", action="store_const", const="4")
    group.add_argument("-6", "--ipv6", dest="ip_version", action="store_const", const="6")
    group.add_argument("-j", "--jobs", type=int, help="Descargas en paralelo (modo chunks).")
    group.add_argument("-s", "--chunk-size", type=int, help="Bytes por parte.")
    group.add_argument("--retries", type=int)
    group.add_argument("--timeout", type=int, help="Timeout de conexión en segundos.")
    group.add_argument("--no-preflight", dest="preflight", action="store_false", default=None)
    group.add_argument("--keep-parts", action="store_true", default=None)
    group.add_argument("--header", action="append", default=[], metavar="'Nombre: valor'")
    return options


def build_parser() -> argparse.ArgumentParser:
    common, download = _common_options(), _download_options()
    parser = argparse.ArgumentParser(
        prog="drive-download.py",
        description="Descarga videos de Google Drive de solo visualización (videoplayback/UMP), los repara y une audio + video.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("process", parents=[common, download], help="Flujo completo de un caso: descargar → reparar → unir → validar.")
    p.add_argument("name", help="Nombre del caso, p. ej. anatomia.1 (genera <work-dir>/anatomia.1.mp4).")
    p.add_argument("--video-url", help=URL_HELP)
    p.add_argument("--audio-url", help=URL_HELP)
    p.add_argument("--video-raw", type=Path, help="Crudo de video ya descargado (p. ej. desde el navegador).")
    p.add_argument("--audio-raw", type=Path, help="Crudo de audio ya descargado.")
    p.add_argument("--max-duration-diff", type=float)
    p.add_argument("--clean", dest="keep_intermediates", action="store_false", default=None,
                   help="Borra los intermedios al terminar (conserva crudos y final).")

    p = sub.add_parser("diagnose", parents=[common], help="Muestra mime, itag, clen, ip y expiración de una URL.")
    p.add_argument("url", help=URL_HELP)

    p = sub.add_parser("download", parents=[common, download], help="Descarga una URL firmada.")
    p.add_argument("url", help=URL_HELP)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--range", metavar="START-END", help="Reemplaza range= antes de descargar (implica --mode as-is).")

    p = sub.add_parser("inspect", parents=[common], help="Detecta qué contiene un archivo descargado.")
    p.add_argument("path", type=Path)
    p.add_argument("--url", help="URL original, para usar mime/itag como pistas. " + URL_HELP)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("repair", parents=[common], help="Extrae la media de un UMP o MP4 envuelto.")
    p.add_argument("path", type=Path)
    p.add_argument("-o", "--output", type=Path)
    p.add_argument("--url", help=URL_HELP)

    p = sub.add_parser("rename", parents=[common], help="Renombra un archivo con la extensión detectada.")
    p.add_argument("path", type=Path)
    p.add_argument("--url", help=URL_HELP)

    p = sub.add_parser("mux", parents=[common], help="Une video + audio sin recodificar.")
    p.add_argument("--video", type=Path)
    p.add_argument("--audio", type=Path)
    p.add_argument("--dir", type=Path, help="Carpeta donde elegir automáticamente. Default: --work-dir")
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--max-duration-diff", type=float)
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("serve", parents=[common], help="Abre la página local para descargar desde el navegador.")
    p.add_argument("--url", default="", help="URL inicial. " + URL_HELP)
    p.add_argument("--host", dest="server_host")
    p.add_argument("--port", dest="server_port", type=int)
    p.add_argument("--filename", dest="browser_filename")
    return parser


def build_config(args: argparse.Namespace) -> DriveDownloadConfig:
    config = DriveDownloadConfig.from_json(args.config) if args.config else DriveDownloadConfig()
    keys = [
        "work_dir", "overwrite", "download_mode", "backend", "ip_version", "jobs", "chunk_size",
        "retries", "timeout", "preflight", "keep_parts", "max_duration_diff", "keep_intermediates",
        "server_host", "server_port", "browser_filename",
    ]
    changes = {key: getattr(args, key) for key in keys if hasattr(args, key)}

    headers = {}
    for raw in getattr(args, "header", []):
        name, separator, value = raw.partition(":")
        if not separator or not name.strip():
            raise DriveDownloadError(f"Header inválido: {raw!r}. Usa 'Nombre: valor'.")
        headers[name.strip()] = value.strip()
    if headers:
        changes["headers"] = headers
    return config.updated(**changes)


def _url(value: str | None) -> SignedUrl | None:
    return SignedUrl.from_arg(value) if value else None


def run(args: argparse.Namespace) -> int:
    config = build_config(args)
    command = args.command

    if command == "process":
        DriveVideoPipeline(config).process(
            args.name,
            video_url=_url(args.video_url),
            audio_url=_url(args.audio_url),
            video_raw=args.video_raw,
            audio_raw=args.audio_raw,
        )
        return 0

    if command == "diagnose":
        print("\n".join(SignedUrl.from_arg(args.url).diagnose()))
        return 0

    if command == "download":
        url = SignedUrl.from_arg(args.url)
        mode = None
        if args.range:
            start, separator, end = args.range.partition("-")
            if not (separator and start.isdigit() and end.isdigit()):
                raise DriveDownloadError("--range debe tener formato START-END, p. ej. 0-1048575.")
            url, mode = url.with_range(int(start), int(end)), "as-is"
        overwrite = True if args.overwrite is None else args.overwrite
        SignedUrlDownloader(config).download(url, args.output, mode=mode, overwrite=overwrite)
        return 0

    inspector = MediaInspector(config)
    if command == "inspect":
        url = _url(args.url)
        detection = inspector.detect(args.path, url.hints() if url else None)
        print(inspector.report(args.path, detection, as_json=args.json))
        return 0

    if command == "repair":
        url = _url(args.url)
        detection = inspector.detect(args.path, url.hints() if url else None)
        print(inspector.report(args.path, detection))
        result = inspector.repair(args.path, args.output, detection=detection, force=args.force)
        print(result.summary())
        return 0

    if command == "rename":
        url = _url(args.url)
        detection = inspector.detect(args.path, url.hints() if url else None)
        target = inspector.rename(args.path, detection, force=args.force)
        print(f"renombrado={target}" if target != args.path else "sin cambios; el nombre ya coincide")
        return 0

    if command == "mux":
        MediaMuxer.require_tools()
        muxer = MediaMuxer(config)
        candidates = [] if (args.video and args.audio) else muxer.scan(args.dir or config.work_dir)
        video, audio = muxer.select(candidates, args.video, args.audio)
        print(f"VIDEO elegido:\n  {video.describe()}\nAUDIO elegido:\n  {audio.describe()}")
        if args.dry_run:
            print("\nCandidatos válidos:")
            print("\n".join(f"  {item.describe()}" for item in candidates) or "  (entradas explícitas)")
            print("\nmodo=dry-run; no se creó archivo final")
            return 0
        final = muxer.mux(video, audio, args.output)
        print(f"final=\n  {final.describe()}")
        return 0

    if command == "serve":
        initial = str(SignedUrl.from_arg(args.url)) if args.url else ""
        BrowserDownloadServer(config, initial).serve_forever(allow_port_fallback=args.server_port is None)
        return 0

    raise DriveDownloadError(f"Subcomando desconocido: {command}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except (DriveDownloadError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ninterrumpido", file=sys.stderr)
        return 130
