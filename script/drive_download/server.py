"""Servidor local para descargar desde el navegador.

No hace de proxy: la página pide la URL firmada desde la pestaña, así que la
red, las cookies y la familia IP son las del navegador. Es la ruta que funciona
cuando curl recibe 403 porque la URL quedó firmada para otra IP (p. ej. IPv6
del navegador en Windows y Python en WSL).
"""

from __future__ import annotations

import errno
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template
from urllib.parse import urlparse

from .config import DriveDownloadConfig
from .errors import DriveDownloadError

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_FILES = {
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/script.js": ("script.js", "text/javascript; charset=utf-8"),
}


class _ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True


class BrowserDownloadServer:
    def __init__(self, config: DriveDownloadConfig | None = None, initial_url: str = "") -> None:
        self.config = config or DriveDownloadConfig()
        self.initial_url = initial_url

    def render_page(self) -> bytes:
        template = Template((STATIC_DIR / "index.html").read_text(encoding="utf-8"))
        page = template.substitute(
            initial_url=html.escape(self.initial_url),
            filename=html.escape(self.config.browser_filename),
            chunk_size=self.config.chunk_size,
            jobs=self.config.browser_jobs,
        )
        return page.encode("utf-8")

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                path = urlparse(self.path).path
                if path == "/":
                    self._send(200, server.render_page(), "text/html; charset=utf-8")
                elif path in STATIC_FILES:
                    filename, content_type = STATIC_FILES[path]
                    try:
                        self._send(200, (STATIC_DIR / filename).read_bytes(), content_type)
                    except OSError:
                        self.send_error(404)
                elif path == "/health":
                    self._send(200, b"OK\n", "text/plain; charset=utf-8")
                else:
                    self.send_error(404)

            def _send(self, status: int, body: bytes, content_type: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                print(f"{self.address_string()} - {format % args}")

        return Handler

    def create(self, allow_port_fallback: bool = True) -> ThreadingHTTPServer:
        host, port = self.config.server_host, self.config.server_port
        try:
            return _ReusableServer((host, port), self._handler())
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
            if not allow_port_fallback:
                raise DriveDownloadError(f"El puerto {port} ya está en uso. Usa otro --port.") from error
            print(f"Puerto {port} ocupado; uso uno libre.")
            return _ReusableServer((host, 0), self._handler())

    def serve_forever(self, allow_port_fallback: bool = True) -> None:
        httpd = self.create(allow_port_fallback)
        host, port = httpd.server_address[:2]
        print(f"Servidor local: http://{host}:{port}/")
        print("Ábrelo en el mismo navegador donde copiaste la URL firmada. Ctrl+C para detener.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nDeteniendo servidor.")
        finally:
            httpd.server_close()
