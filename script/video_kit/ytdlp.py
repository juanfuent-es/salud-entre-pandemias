"""YouTube y los demás sitios que soporta yt-dlp."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from .config import AppConfig
from .jobs import JobContext

try:
    import yt_dlp
    from yt_dlp.utils import DownloadCancelled, DownloadError
except ImportError:  # la interfaz muestra cómo instalarlo
    yt_dlp = None  # type: ignore[assignment]
    DownloadCancelled = DownloadError = Exception  # type: ignore[misc,assignment]

OPTIONS = {
    "video": "Video MP4 compatible (H.264 + AAC)",
    "best": "Video en máxima calidad (MKV)",
    "audio": "Solo audio (M4A)",
    "subs": "Subtítulos (SRT)",
}
FRIENDLY_ERRORS = [
    (r"not a bot|Sign in to confirm", "YouTube pide iniciar sesión (bloqueo anti-bots). Exporta tus cookies a un cookies.txt y arranca con --cookies."),
    (r"confirm your age|age-restricted|inappropriate for some users", "Restringido por edad: necesita cookies de una cuenta (--cookies)."),
    (r"Private video", "Es un video privado."),
    (r"members-only|Join this channel", "Solo para miembros del canal."),
    (r"Premieres in|This live event will begin", "Es un estreno o directo que todavía no empieza."),
    (r"Unsupported URL", "Este sitio no está soportado por yt-dlp."),
    (r"video (is )?unavailable|not available", "El video no está disponible (borrado, bloqueado en tu país o privado)."),
    (r"HTTP Error 404", "La página no existe (404)."),
    (r"Unable to download webpage|getaddrinfo|Name or service not known", "No hay conexión o el sitio no responde."),
    (r"DRM", "El video tiene DRM: no se puede descargar."),
]
PP_MESSAGES = {
    "Merger": "Uniendo audio y video",
    "FFmpegExtractAudio": "Extrayendo audio",
    "FFmpegSubtitlesConvertor": "Convirtiendo subtítulos a SRT",
    "FFmpegFixupM4a": "Corrigiendo contenedor",
    "FFmpegFixupM3u8": "Corrigiendo contenedor",
    "MoveFiles": "Guardando archivo",
}


def friendly_error(raw: str) -> str:
    text = re.sub(r"^ERROR:\s*", "", raw.strip())
    text = re.sub(r"^\[[^\]]+\]\s*[\w-]+:\s*", "", text)
    for pattern, message in FRIENDLY_ERRORS:
        if re.search(pattern, text, re.IGNORECASE):
            return f"{message} ({text[:160]})"
    return text[:300]


def _fmt_bytes(value: float | None) -> str:
    if not value:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{value:.0f} B"
        value /= 1024
    return "?"


class YtDlpProvider:
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    # --- Entorno --------------------------------------------------------------
    @staticmethod
    def version() -> str | None:
        return yt_dlp.version.__version__ if yt_dlp else None

    @staticmethod
    def js_runtime() -> tuple[str, str] | None:
        for name in ("deno", "node", "bun"):
            path = shutil.which(name)
            if path:
                return name, path
        return None

    def _base_params(self) -> dict:
        if yt_dlp is None:
            raise RuntimeError("yt-dlp no está instalado. Ejecuta: .venv/bin/pip install -r requirements.txt")
        params: dict = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "noplaylist": True,
            "windowsfilenames": True,
        }
        runtime = self.js_runtime()
        if runtime:
            params["js_runtimes"] = {runtime[0]: {"path": runtime[1]}}
        if self.config.cookies_file:
            params["cookiefile"] = str(self.config.cookies_file)
        return params

    # --- Análisis -------------------------------------------------------------
    def analyze(self, url: str) -> dict:
        params = {
            **self._base_params(),
            "skip_download": True,
            "extract_flat": "in_playlist",
            "playlistend": self.config.playlist_preview,
        }
        try:
            with yt_dlp.YoutubeDL(params) as ydl:
                info = ydl.extract_info(url, download=False)
        except DownloadError as error:
            return {"provider": "yt-dlp", "ok": False, "reason": friendly_error(str(error)), "url": url}

        site = info.get("extractor_key") or info.get("extractor") or "sitio"
        if info.get("_type") == "playlist":
            entries = [
                {
                    "title": entry.get("title") or entry.get("id"),
                    "url": entry.get("url") or entry.get("webpage_url"),
                    "duration": entry.get("duration"),
                }
                for entry in info.get("entries") or []
                if entry
            ]
            return {
                "provider": "yt-dlp",
                "site": site,
                "kind": "playlist",
                "ok": bool(entries),
                "reason": "" if entries else "La playlist está vacía o es privada.",
                "title": info.get("title"),
                "uploader": info.get("uploader") or info.get("channel"),
                "count": info.get("playlist_count") or len(entries),
                "entries": entries,
                "url": url,
            }

        formats = info.get("formats") or ([info] if info.get("url") else [])
        video_formats = [item for item in formats if item.get("vcodec") not in (None, "none")]
        live_status = info.get("live_status")
        reason = ""
        if live_status == "is_live":
            reason = "Es una transmisión en vivo: espera a que termine."
        elif live_status == "is_upcoming":
            reason = "Es un estreno o directo que todavía no empieza."
        elif formats and all(item.get("has_drm") for item in formats):
            reason = "El video tiene DRM: no se puede descargar."
        elif not formats:
            reason = "No encontré formatos descargables."

        subtitles = sorted(set(info.get("subtitles") or {}))
        auto_subs = sorted(set(info.get("automatic_captions") or {}))
        wanted = [lang for lang in auto_subs if lang in self.config.subtitle_langs]
        subtitles = [lang for lang in subtitles if lang in self.config.subtitle_langs] or subtitles
        options = dict(OPTIONS)
        if not video_formats:
            options.pop("video")
            options.pop("best")
        if not (set(subtitles) & set(self.config.subtitle_langs) or wanted):
            options.pop("subs")

        return {
            "provider": "yt-dlp",
            "site": site,
            "kind": "video",
            "ok": not reason,
            "reason": reason,
            "id": info.get("id"),
            "title": info.get("title"),
            "uploader": info.get("uploader") or info.get("channel"),
            "duration": info.get("duration"),
            "thumbnail": info.get("thumbnail"),
            "url": info.get("webpage_url") or url,
            "max_height": max((item.get("height") or 0 for item in video_formats), default=0) or None,
            "has_h264": any(str(item.get("vcodec", "")).startswith("avc1") for item in video_formats),
            "subtitles": subtitles,
            "auto_subtitles": wanted,
            "options": options,
        }

    # --- Descarga -------------------------------------------------------------
    def _download_params(self, option: str) -> dict:
        downloads = self.config.downloads_dir
        params = {
            **self._base_params(),
            "paths": {"home": str(downloads), "temp": str(downloads / ".tmp")},
            "outtmpl": {"default": self.config.filename_template},
            "continuedl": True,
            "updatetime": False,
        }
        if option == "video":
            params["format"] = "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/b[vcodec^=avc1][acodec^=mp4a]/bv*+ba/b"
            params["merge_output_format"] = "mp4"
        elif option == "best":
            params["format"] = "bv*+ba/b"
            params["merge_output_format"] = "mkv"
        elif option == "audio":
            params["format"] = "ba[ext=m4a]/ba/b"
            params["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}]
        elif option == "subs":
            params.update(
                skip_download=True,
                writesubtitles=True,
                writeautomaticsub=True,
                subtitleslangs=self.config.subtitle_langs,
                subtitlesformat="srt/vtt/best",
                postprocessors=[{"key": "FFmpegSubtitlesConvertor", "format": "srt"}],
            )
        else:
            raise ValueError(f"Opción desconocida: {option}")
        return params

    def download(self, context: JobContext, url: str, option: str) -> None:
        streams: dict[str, int] = {}
        params = self._download_params(option)
        total_streams = 2 if "+" in params.get("format", "") else 1

        def on_progress(data: dict) -> None:
            if context.job.cancel_requested:
                raise DownloadCancelled("cancelado")
            filename = data.get("tmpfilename") or data.get("filename") or ""
            index = streams.setdefault(filename, len(streams) + 1)
            info = data.get("info_dict") or {}
            kind = "audio" if info.get("vcodec") in (None, "none") and info.get("acodec") not in (None, "none") else "video"
            if data.get("status") == "downloading":
                done = data.get("downloaded_bytes") or 0
                total = data.get("total_bytes") or data.get("total_bytes_estimate")
                part = f" {index}/{max(total_streams, index)}" if total_streams > 1 else ""
                speed = f" · {_fmt_bytes(data.get('speed'))}/s" if data.get("speed") else ""
                eta = f" · faltan {int(data['eta'])} s" if data.get("eta") is not None else ""
                context.update(
                    status="downloading",
                    message=f"Descargando {kind}{part}: {_fmt_bytes(done)} de {_fmt_bytes(total)}{speed}{eta}",
                    progress=(done / total) if total else None,
                )
            elif data.get("status") == "finished":
                context.update(status="processing", message="Descarga terminada, procesando…", progress=None)

        def on_postprocess(data: dict) -> None:
            if data.get("status") == "started":
                name = data.get("postprocessor", "")
                context.update(status="processing", message=PP_MESSAGES.get(name, f"Procesando ({name})"), progress=None)

        params["progress_hooks"] = [on_progress]
        params["postprocessor_hooks"] = [on_postprocess]

        try:
            with yt_dlp.YoutubeDL(params) as ydl:
                info = ydl.extract_info(url, download=True)
        except (DownloadError, DownloadCancelled) as error:
            if context.job.cancel_requested:
                self._remove_partials(streams)
                raise
            raise RuntimeError(friendly_error(str(error))) from error

        files = self._find_outputs(info, option)
        if not files:
            if option == "subs":
                raise RuntimeError("No hay subtítulos en español ni en inglés para este video.")
            raise RuntimeError("yt-dlp terminó sin generar archivos.")
        context.add_files(files)

    @staticmethod
    def _remove_partials(streams: dict[str, int]) -> None:
        for name in streams:
            for candidate in (Path(name), Path(f"{name}.part"), Path(f"{name}.ytdl")):
                if candidate.name and candidate.is_file():
                    candidate.unlink(missing_ok=True)

    def _find_outputs(self, info: dict, option: str) -> list[Path]:
        if option != "subs":
            paths = [Path(item["filepath"]) for item in info.get("requested_downloads") or [] if item.get("filepath")]
            return [path for path in paths if path.is_file()]
        # Los subtítulos cambian de extensión al convertirse: se buscan por el [id].
        marker = f"[{info.get('id')}]"
        downloads = self.config.downloads_dir
        return sorted(
            path for path in downloads.iterdir()
            if path.is_file() and marker in path.name and path.suffix in {".srt", ".vtt"}
        ) if downloads.is_dir() else []
