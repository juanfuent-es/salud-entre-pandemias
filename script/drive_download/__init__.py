"""Descarga de videos de Google Drive de solo visualización.

Copia refactorizada de ~/ofidio (scripts originales sin modificar), organizada
en clases reutilizables:

- ``DriveDownloadConfig``: todas las variables editables.
- ``SignedUrl``: la URL ``videoplayback`` y sus parámetros.
- ``SignedUrlDownloader``: descarga completa o por partes (curl/urllib).
- ``MediaInspector``: detecta UMP/MP4 envuelto y repara.
- ``MediaMuxer``: ffprobe + unión de audio y video con ffmpeg.
- ``DriveVideoPipeline``: el flujo completo de un caso.
- ``BrowserDownloadServer``: página local para descargar desde el navegador.
"""

from .config import DriveDownloadConfig, NamingScheme
from .downloader import SignedUrlDownloader
from .errors import DriveDownloadError
from .inspector import Detection, MediaInspector
from .muxer import MediaInfo, MediaMuxer
from .pipeline import DriveVideoPipeline
from .server import BrowserDownloadServer
from .signed_url import SignedUrl

__all__ = [
    "BrowserDownloadServer",
    "Detection",
    "DriveDownloadConfig",
    "DriveDownloadError",
    "DriveVideoPipeline",
    "MediaInfo",
    "MediaInspector",
    "MediaMuxer",
    "NamingScheme",
    "SignedUrl",
    "SignedUrlDownloader",
]
