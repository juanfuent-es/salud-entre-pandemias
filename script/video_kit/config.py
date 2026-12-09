"""Variables de video-kit. Edita aquí o usa las opciones de ``script/video-kit.py``."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class AppConfig:
    host: str = "127.0.0.1"  # solo local: no lo expongas a la red
    port: int = 8740
    downloads_dir: Path = ROOT / "downloads"
    max_workers: int = 2  # descargas simultáneas

    # YouTube y otros sitios (yt-dlp)
    filename_template: str = "%(title).150B [%(id)s].%(ext)s"
    # Idiomas exactos: patrones como "es.*" también piden traducciones automáticas
    # ("es-en") que YouTube limita con HTTP 429.
    subtitle_langs: list[str] = field(default_factory=lambda: ["es", "es-419", "es-ES", "es-MX", "en", "en-US", "en-GB"])
    cookies_file: Path | None = None  # cookies.txt si YouTube pide iniciar sesión
    playlist_preview: int = 50  # cuántos videos listar de una playlist

    # Drive
    drive_jobs: int = 4
    drive_chunk_size: int = 1024 * 1024
    drive_ip_version: str = "auto"
    drive_keep_intermediates: bool = False

    @property
    def drive_work_dir(self) -> Path:
        return self.downloads_dir / ".drive-work"

    @property
    def uploads_dir(self) -> Path:
        return self.downloads_dir / ".uploads"
