"""Configuración editable del descargador de Google Drive.

Todas las variables viven aquí. Hay tres formas de cambiarlas, de menor a mayor
prioridad:

1. Editar los valores por defecto de este archivo.
2. Pasar un JSON con ``--config archivo.json`` (solo las claves que cambien).
3. Usar las opciones de línea de comandos (``--jobs 8``, ``--work-dir ...``).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


@dataclass
class NamingScheme:
    """Plantillas de nombres para cada caso. ``{name}`` es el nombre del caso.

    Por defecto reproduce la convención usada en ofidio (``test.md``)::

        video.anatomia.1                 crudo descargado (video)
        audio.anatomia.1                 crudo descargado (audio)
        video.anatomia.1-only.mp4        video reparado
        audio.anatomia.1-extracted.m4a   audio extraído del UMP
        audio.anatomia.1.m4a             audio remuxeado
        anatomia.1.mp4                   final con audio + video
    """

    video_raw: str = "video.{name}"
    audio_raw: str = "audio.{name}"
    video_repaired: str = "video.{name}-only.mp4"
    audio_extracted: str = "audio.{name}-extracted.m4a"
    audio_remuxed: str = "audio.{name}.m4a"
    final: str = "{name}.mp4"

    def path(self, template: str, work_dir: Path, name: str) -> Path:
        return work_dir / template.format(name=name)


@dataclass
class DriveDownloadConfig:
    # --- Carpetas ---------------------------------------------------------
    work_dir: Path = Path("drive-downloads")

    # --- Descarga ---------------------------------------------------------
    download_mode: str = "chunks"  # chunks | full | as-is
    backend: str = "curl"  # curl | urllib (urllib no puede forzar IPv4/IPv6)
    ip_version: str = "auto"  # auto (según ip= de la URL) | 4 | 6 | any
    chunk_size: int = 1024 * 1024
    jobs: int = 4
    retries: int = 5
    timeout: int = 60
    preflight: bool = True
    keep_parts: bool = False
    headers: dict[str, str] = field(
        default_factory=lambda: {"Accept": "*/*", "User-Agent": "Mozilla/5.0"}
    )

    # --- Reparación ---------------------------------------------------------
    sample_size: int = 4 * 1024 * 1024
    max_recoverable_gap: int = 256
    skip_sidx: bool = True
    check_growing: bool = True  # no repara si el archivo sigue creciendo

    # --- Unión audio + video ------------------------------------------------
    max_duration_diff: float = 3.0
    faststart: bool = True

    # --- Pipeline -----------------------------------------------------------
    overwrite: bool = False
    keep_intermediates: bool = True
    naming: NamingScheme = field(default_factory=NamingScheme)

    # --- Servidor del navegador ---------------------------------------------
    server_host: str = "127.0.0.1"
    server_port: int = 8765
    browser_filename: str = "video-completo.mp4"
    browser_jobs: int = 3

    @classmethod
    def from_json(cls, path: Path) -> "DriveDownloadConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls().updated(**data)

    def updated(self, **changes: object) -> "DriveDownloadConfig":
        """Devuelve una copia con los cambios dados; ignora los valores ``None``."""
        known = {item.name for item in fields(self)}
        unknown = set(changes) - known
        if unknown:
            raise ValueError(f"Claves de configuración desconocidas: {', '.join(sorted(unknown))}")

        data = {item.name: getattr(self, item.name) for item in fields(self)}
        for key, value in changes.items():
            if value is None:
                continue
            if key == "work_dir":
                value = Path(value)  # type: ignore[arg-type]
            elif key == "naming" and isinstance(value, dict):
                value = NamingScheme(**{**asdict(self.naming), **value})
            elif key == "headers" and isinstance(value, dict):
                value = {**self.headers, **value}
            data[key] = value

        config = type(self)(**data)
        config.validate()
        return config

    def validate(self) -> None:
        if self.download_mode not in {"chunks", "full", "as-is"}:
            raise ValueError("download_mode debe ser chunks, full o as-is.")
        if self.backend not in {"curl", "urllib"}:
            raise ValueError("backend debe ser curl o urllib.")
        if str(self.ip_version) not in {"auto", "4", "6", "any"}:
            raise ValueError("ip_version debe ser auto, 4, 6 o any.")
        if self.chunk_size <= 0 or self.jobs <= 0:
            raise ValueError("chunk_size y jobs deben ser mayores que cero.")
