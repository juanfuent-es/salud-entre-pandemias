"""Drive de solo visualización: URLs ``videoplayback`` → MP4, usando drive_download."""

from __future__ import annotations

import datetime as dt
import re
import shutil
import urllib.parse
from pathlib import Path

from drive_download import DriveDownloadConfig, DriveDownloadError, DriveVideoPipeline, SignedUrl
from drive_download.config import NamingScheme

from .config import AppConfig
from .jobs import JobContext

STAGE_STATUS = {
    "start": "downloading",
    "download-video": "downloading",
    "download-audio": "downloading",
    "repair": "processing",
    "mux": "processing",
    "done": "processing",
}

STAGE_MESSAGES = {
    "start": "Preparando…",
    "repair": "Quitando el envoltorio UMP de Drive",
    "mux": "Uniendo audio y video",
    "done": "Guardando archivo",
}


def safe_name(value: str) -> str:
    value = re.sub(r"[^\w.\- ]+", "-", value.strip(), flags=re.UNICODE).strip(" .-")
    return value[:120] or f"drive-{dt.datetime.now():%Y%m%d-%H%M%S}"


def unique_path(path: Path) -> Path:
    counter = 2
    candidate = path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
        counter += 1
    return candidate


class DriveProvider:
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    # --- Reconocer links ------------------------------------------------------
    @staticmethod
    def is_videoplayback(url: str) -> bool:
        parts = urllib.parse.urlsplit(url)
        return parts.path.endswith("/videoplayback") and (
            parts.netloc.endswith(".drive.google.com") or "source=webdrive" in parts.query
        )

    @staticmethod
    def is_drive_page(url: str) -> bool:
        host = urllib.parse.urlsplit(url).netloc
        return host in {"drive.google.com", "docs.google.com"}

    # --- Análisis -------------------------------------------------------------
    def analyze(self, raw_url: str) -> dict:
        url = SignedUrl(raw_url)
        mime = url.param("mime") or ""
        role = "audio" if mime.startswith("audio/") else "video" if mime.startswith("video/") else ""
        reason = ""
        if url.is_expired:
            reason = "La URL ya expiró. Vuelve a reproducir el video y copia una URL nueva desde DevTools."
        elif not url.clen:
            reason = "La URL no trae clen= (tamaño); copia otra petición videoplayback."
        elif not role:
            reason = "La URL no dice si es video o audio (mime=)."

        expires = (
            dt.datetime.fromtimestamp(url.expire).astimezone().isoformat(timespec="minutes")
            if url.expire else None
        )
        return {
            "provider": "drive",
            "site": "Google Drive",
            "kind": "drive-track",
            "ok": not reason,
            "reason": reason,
            "role": role,
            "mime": mime,
            "itag": url.param("itag"),
            "size": url.clen,
            "duration": float(url.param("dur") or 0) or None,
            "expires": expires,
            "signed_ip": url.signed_ip,
            "ip_family": url.ip_family,
            "browser_url": str(url.full_range()) if url.clen else None,
            "url": str(url),
        }

    # --- Trabajos -------------------------------------------------------------
    def _pipeline(self, context: JobContext) -> DriveVideoPipeline:
        def reporter(stage: str, message: str, progress: float | None) -> None:
            role = stage.split("-")[-1]
            if stage.startswith("download-"):
                text = f"Descargando {role}: {message.split(': ', 1)[-1]}" if progress is not None else f"Descargando {role}…"
            else:
                text = STAGE_MESSAGES.get(stage, message)
            context.update(status=STAGE_STATUS.get(stage, "processing"), message=text, progress=progress)

        config = DriveDownloadConfig(
            work_dir=self.config.drive_work_dir,
            jobs=self.config.drive_jobs,
            chunk_size=self.config.drive_chunk_size,
            ip_version=self.config.drive_ip_version,
            overwrite=True,
            keep_intermediates=self.config.drive_keep_intermediates,
            naming=NamingScheme(),
        )
        config.validate()
        return DriveVideoPipeline(config, reporter=reporter)

    def download(self, context: JobContext, name: str, video_url: str, audio_url: str) -> None:
        pipeline = self._pipeline(context)
        work_name = f"{name}.{context.job.id}"
        try:
            pipeline.process(work_name, video_url=SignedUrl(video_url), audio_url=SignedUrl(audio_url))
        except DriveDownloadError as error:
            raise DriveDownloadError(
                f"{error}\n\nSi la URL sigue vigente, usa «¿Falló con 403? Descarga desde el navegador»: "
                "baja las dos pistas con el navegador y arrástralas a video-kit."
            ) from error
        self._finish(context, pipeline, work_name, name)

    def process_files(self, context: JobContext, name: str, video_file: Path, audio_file: Path) -> None:
        pipeline = self._pipeline(context)
        work_name = f"{name}.{context.job.id}"
        pipeline.process(work_name, video_raw=video_file, audio_raw=audio_file)
        self._finish(context, pipeline, work_name, name, uploaded=(video_file, audio_file))

    def _finish(
        self,
        context: JobContext,
        pipeline: DriveVideoPipeline,
        work_name: str,
        name: str,
        uploaded: tuple[Path, ...] = (),
    ) -> None:
        paths = pipeline.paths(work_name)
        final = unique_path(self.config.downloads_dir / f"{name}.mp4")
        shutil.move(str(paths.final), final)
        # Los crudos ya no sirven (la URL expira); se conservan solo si algo falla.
        for path in (paths.video_raw, paths.audio_raw, *uploaded):
            Path(path).unlink(missing_ok=True)
        context.add_files([final])
