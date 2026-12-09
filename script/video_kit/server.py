"""Servidor local de video-kit: interfaz + API JSON.

Solo escucha en 127.0.0.1. Además rechaza peticiones con otro ``Host`` (DNS
rebinding) o con ``Origin`` ajeno, para que otra página abierta en tu
navegador no pueda lanzar descargas en tu máquina.
"""

from __future__ import annotations

import json
import mimetypes
import re
import shutil
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from drive_download import MediaInspector

from .config import AppConfig
from .drive import DriveProvider, safe_name
from .jobs import Job, JobManager
from .ytdlp import YtDlpProvider

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
HIDDEN_SUFFIXES = (".part", ".ytdl", ".tmp", ".temp")
MAX_JSON = 1024 * 1024


class HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class VideoKit:
    """Estado compartido: configuración, proveedores y cola de trabajos."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        for folder in (config.downloads_dir, config.uploads_dir, config.drive_work_dir):
            folder.mkdir(parents=True, exist_ok=True)
        # Subidas de Drive que nunca se procesaron (más de un día).
        for stale in config.uploads_dir.iterdir():
            if stale.is_file() and time.time() - stale.stat().st_mtime > 86400:
                stale.unlink(missing_ok=True)
        self.jobs = JobManager(config.max_workers)
        self.ytdlp = YtDlpProvider(config)
        self.drive = DriveProvider(config)

    # --- Análisis -------------------------------------------------------------
    def analyze(self, url: str) -> dict:
        url = url.strip()
        if not re.match(r"^https?://", url):
            raise HttpError(400, "Pega un link que empiece con http:// o https://")
        if self.drive.is_videoplayback(url):
            return self.drive.analyze(url)
        result = self.ytdlp.analyze(url)
        if self.drive.is_drive_page(url) and not result.get("ok"):
            result["drive_help"] = True
            result["reason"] = (
                "Este archivo de Drive no permite la descarga directa (es de solo visualización). "
                "Usa el método videoplayback: abajo están los pasos."
            )
        return result

    # --- Trabajos -------------------------------------------------------------
    def create_job(self, data: dict) -> Job:
        kind = data.get("kind")
        if kind == "youtube":
            url, option = str(data.get("url", "")), str(data.get("option", "video"))
            if not re.match(r"^https?://", url):
                raise HttpError(400, "Falta el link.")
            job = Job(kind="youtube", title=str(data.get("title") or url), source=url, option=option)
            return self.jobs.submit(job, lambda ctx: self.ytdlp.download(ctx, url, option))

        name = safe_name(str(data.get("name") or ""))
        if kind == "drive":
            video_url, audio_url = str(data.get("video_url", "")), str(data.get("audio_url", ""))
            if not (self.drive.is_videoplayback(video_url) and self.drive.is_videoplayback(audio_url)):
                raise HttpError(400, "Faltan las dos URLs videoplayback (video y audio).")
            job = Job(kind="drive", title=f"{name}.mp4", source="Google Drive (URLs)", option="drive")
            return self.jobs.submit(job, lambda ctx: self.drive.download(ctx, name, video_url, audio_url))

        if kind == "drive-files":
            video_file = self._upload_path(data.get("video_upload"))
            audio_file = self._upload_path(data.get("audio_upload"))
            job = Job(kind="drive", title=f"{name}.mp4", source="Google Drive (archivos)", option="drive")
            return self.jobs.submit(job, lambda ctx: self.drive.process_files(ctx, name, video_file, audio_file))

        raise HttpError(400, f"Tipo de trabajo desconocido: {kind}")

    def _upload_path(self, upload_id: object) -> Path:
        if not isinstance(upload_id, str) or not re.fullmatch(r"[0-9a-f]{32}", upload_id):
            raise HttpError(400, "Falta subir el archivo de video o de audio.")
        path = self.config.uploads_dir / upload_id
        if not path.is_file():
            raise HttpError(404, "El archivo subido ya no existe; vuelve a soltarlo.")
        return path

    def save_upload(self, stream, length: int, filename: str) -> dict:
        upload_id = uuid.uuid4().hex
        path = self.config.uploads_dir / upload_id
        remaining = length
        with path.open("wb") as file:
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    path.unlink(missing_ok=True)
                    raise HttpError(400, "La subida se cortó.")
                file.write(chunk)
                remaining -= len(chunk)
        detection = MediaInspector().detect(path)
        usable = detection.repairable or detection.playable_as_is
        if not usable:
            path.unlink(missing_ok=True)
        return {
            "id": upload_id,
            "filename": filename,
            "size": length,
            "role": detection.role,
            "kind": detection.kind,
            "usable": usable,
            "reason": detection.reason,
        }

    # --- Biblioteca -----------------------------------------------------------
    def list_files(self) -> list[dict]:
        folder = self.config.downloads_dir
        files = [
            path for path in folder.iterdir()
            if path.is_file() and not path.name.startswith(".") and not path.name.endswith(HIDDEN_SUFFIXES)
        ]
        files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
        return [{"name": path.name, "size": path.stat().st_size, "mtime": path.stat().st_mtime} for path in files]

    def file_path(self, name: str) -> Path:
        folder = self.config.downloads_dir.resolve()
        path = (folder / name).resolve()
        if path.parent != folder or not path.is_file() or path.name.startswith("."):
            raise HttpError(404, "No existe ese archivo.")
        return path

    def health(self) -> dict:
        runtime = YtDlpProvider.js_runtime()
        return {
            "yt_dlp": YtDlpProvider.version(),
            "ffmpeg": shutil.which("ffmpeg") is not None,
            "ffprobe": shutil.which("ffprobe") is not None,
            "curl": shutil.which("curl") is not None,
            "js_runtime": runtime[0] if runtime else None,
            "cookies": bool(self.config.cookies_file),
            "downloads_dir": str(self.config.downloads_dir),
        }


def make_handler(app: VideoKit) -> type[BaseHTTPRequestHandler]:
    port = app.config.port
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{host}" for host in allowed_hosts}

    class Handler(BaseHTTPRequestHandler):
        server_version = "video-kit"

        # --- Ruteo ------------------------------------------------------------
        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def do_DELETE(self) -> None:
            self._dispatch("DELETE")

        def _dispatch(self, method: str) -> None:
            try:
                self._check_origin(method)
                path = urllib.parse.urlsplit(self.path).path
                self._route(method, path)
            except HttpError as error:
                self._json({"error": str(error)}, error.status)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as error:  # noqa: BLE001
                self._json({"error": f"Error interno: {error}"}, 500)
                raise

        def _route(self, method: str, path: str) -> None:
            if method == "GET" and path in STATIC:
                filename, content_type = STATIC[path]
                return self._bytes((STATIC_DIR / filename).read_bytes(), content_type)
            if method == "GET" and path == "/api/health":
                return self._json(app.health())
            if method == "POST" and path == "/api/analyze":
                return self._json(app.analyze(str(self._read_json().get("url", ""))))
            if method == "GET" and path == "/api/jobs":
                return self._json(app.jobs.list())
            if method == "POST" and path == "/api/jobs":
                return self._json(app.create_job(self._read_json()).public(), 201)
            match = re.fullmatch(r"/api/jobs/([0-9a-f]+)(/cancel)?", path)
            if match and method == "POST" and match.group(2):
                return self._json({"ok": app.jobs.cancel(match.group(1))})
            if match and method == "DELETE" and not match.group(2):
                return self._json({"ok": app.jobs.remove(match.group(1))})
            if method == "POST" and path == "/api/uploads":
                return self._upload()
            if method == "GET" and path == "/api/files":
                return self._json(app.list_files())
            if path.startswith("/files/"):
                name = urllib.parse.unquote(path[len("/files/"):])
                if method == "GET":
                    return self._send_file(app.file_path(name))
                if method == "DELETE":
                    app.file_path(name).unlink()
                    return self._json({"ok": True})
            raise HttpError(404, "No encontrado.")

        # --- Seguridad --------------------------------------------------------
        def _check_origin(self, method: str) -> None:
            if self.headers.get("Host") not in allowed_hosts:
                raise HttpError(403, "Host no permitido.")
            origin = self.headers.get("Origin")
            if method != "GET" and origin and origin not in allowed_origins:
                raise HttpError(403, "Origen no permitido.")
            fetch_site = self.headers.get("Sec-Fetch-Site")
            if method != "GET" and fetch_site not in (None, "same-origin", "none"):
                raise HttpError(403, "Petición entre sitios bloqueada.")

        # --- Entrada ----------------------------------------------------------
        def _length(self) -> int:
            try:
                return int(self.headers.get("Content-Length", "0"))
            except ValueError as error:
                raise HttpError(411, "Content-Length inválido.") from error

        def _read_json(self) -> dict:
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                raise HttpError(415, "Se esperaba JSON.")
            length = self._length()
            if length > MAX_JSON:
                raise HttpError(413, "Petición demasiado grande.")
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError as error:
                raise HttpError(400, "JSON inválido.") from error
            if not isinstance(data, dict):
                raise HttpError(400, "Se esperaba un objeto JSON.")
            return data

        def _upload(self) -> None:
            if self.headers.get("Content-Type") != "application/octet-stream":
                raise HttpError(415, "Se esperaba application/octet-stream.")
            length = self._length()
            if length <= 0:
                raise HttpError(400, "Archivo vacío.")
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            filename = (query.get("filename") or ["archivo"])[0][:200]
            self._json(app.save_upload(self.rfile, length, filename), 201)

        # --- Salida -----------------------------------------------------------
        def _bytes(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: object, status: int = 200) -> None:
            self._bytes(json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

        def _send_file(self, path: Path) -> None:
            size = path.stat().st_size
            start, end, status = 0, size - 1, 200
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if match and size:
                if match.group(1):
                    start = int(match.group(1))
                    end = min(int(match.group(2) or end), size - 1)
                elif match.group(2):
                    start = max(0, size - int(match.group(2)))
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                status = 206

            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            disposition = "inline" if query.get("inline") else "attachment"
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{urllib.parse.quote(path.name)}")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with path.open("rb") as file:
                file.seek(start)
                remaining = end - start + 1
                while remaining:
                    chunk = file.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def log_message(self, format: str, *args: object) -> None:
            if "/api/jobs" in self.path and self.command == "GET":
                return  # la interfaz consulta cada segundo
            print(f"{self.command} {self.path.split('?')[0]} → {args[1] if len(args) > 1 else ''}")

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(config: AppConfig) -> None:
    app = VideoKit(config)
    httpd = _Server((config.host, config.port), make_handler(app))
    print(f"video-kit listo en http://{config.host}:{config.port}/")
    print(f"Descargas en: {config.downloads_dir}")
    print("Ctrl+C para detener.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nDeteniendo video-kit.")
    finally:
        httpd.server_close()
