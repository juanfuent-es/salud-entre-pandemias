"""Flujo completo de un caso: descargar → reparar → remuxear audio → unir → validar."""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import DriveDownloadConfig
from .downloader import SignedUrlDownloader
from .errors import DriveDownloadError
from .inspector import Detection, MediaInspector
from .muxer import MediaInfo, MediaMuxer
from .signed_url import SignedUrl


# reporter(etapa, mensaje, progreso 0..1 o None). Etapas: download-video,
# download-audio, repair, mux, done. Si lanza una excepción, el caso se cancela.
Reporter = Callable[[str, str, "float | None"], None]


def _stderr_reporter(stage: str, message: str, progress: float | None) -> None:
    if progress is None or progress >= 1:
        print(message, file=sys.stderr, flush=True)


@dataclass
class CasePaths:
    video_raw: Path
    audio_raw: Path
    video_repaired: Path
    audio_extracted: Path
    audio_remuxed: Path
    final: Path

    def intermediates(self) -> list[Path]:
        return [self.video_repaired, self.audio_extracted, self.audio_remuxed]


class DriveVideoPipeline:
    """Orquesta las clases de descarga, inspección y unión para un caso ``name``.

    Ejemplo desde Python::

        from drive_download import DriveDownloadConfig, DriveVideoPipeline

        config = DriveDownloadConfig(work_dir=Path("drive-downloads"), jobs=8)
        DriveVideoPipeline(config).process(
            "anatomia.1",
            video_url=SignedUrl.from_arg("@video.txt"),
            audio_url=SignedUrl.from_arg("@audio.txt"),
        )
    """

    def __init__(self, config: DriveDownloadConfig | None = None, reporter: Reporter | None = None) -> None:
        self.config = config or DriveDownloadConfig()
        self.reporter = reporter or _stderr_reporter
        self._stage = "start"
        self.downloader = SignedUrlDownloader(self.config, on_progress=self._on_download_progress)
        self.inspector = MediaInspector(self.config)
        self.muxer = MediaMuxer(self.config)

    def paths(self, name: str, video_raw: Path | None = None, audio_raw: Path | None = None) -> CasePaths:
        naming, work_dir = self.config.naming, self.config.work_dir
        return CasePaths(
            video_raw=Path(video_raw) if video_raw else naming.path(naming.video_raw, work_dir, name),
            audio_raw=Path(audio_raw) if audio_raw else naming.path(naming.audio_raw, work_dir, name),
            video_repaired=naming.path(naming.video_repaired, work_dir, name),
            audio_extracted=naming.path(naming.audio_extracted, work_dir, name),
            audio_remuxed=naming.path(naming.audio_remuxed, work_dir, name),
            final=naming.path(naming.final, work_dir, name),
        )

    def process(
        self,
        name: str,
        video_url: SignedUrl | None = None,
        audio_url: SignedUrl | None = None,
        video_raw: Path | None = None,
        audio_raw: Path | None = None,
    ) -> MediaInfo:
        MediaMuxer.require_tools()
        paths = self.paths(name, video_raw, audio_raw)
        overwrite = self.config.overwrite
        self._log("start", f"== caso {name} → {paths.final}")

        if paths.final.exists() and not overwrite:
            raise DriveDownloadError(f"Ya existe {paths.final}. Usa --overwrite para regenerarlo.")

        # 1. Crudos: descarga solo si falta (o si se pidió --overwrite).
        self._ensure_raw("video", paths.video_raw, video_url)
        self._ensure_raw("audio", paths.audio_raw, audio_url)

        # 2. Reparar/extraer cada pista y comprobar que cada una es lo que dice ser.
        video_track = self._prepare_track("video", paths.video_raw, paths.video_repaired, video_url)
        audio_track = self._prepare_track("audio", paths.audio_raw, paths.audio_extracted, audio_url)

        # 3. Remux del audio a un .m4a convencional (sin recodificar).
        self._log("mux", f"remux audio → {paths.audio_remuxed}")
        self.muxer.remux(audio_track, paths.audio_remuxed, overwrite=True)

        # 4. Unir y validar.
        video, audio = self.muxer.select([], video_track, paths.audio_remuxed)
        self._log("mux", f"uniendo video + audio → {paths.final.name}")
        final = self.muxer.mux(video, audio, paths.final, overwrite=True)
        self._log("done", f"final: {final.describe()}", 1.0)

        if not self.config.keep_intermediates:
            for path in paths.intermediates():
                if path != paths.final:
                    path.unlink(missing_ok=True)
            self._log("done", "intermedios eliminados (los crudos se conservan)")
        return final

    # --- Avisos ---------------------------------------------------------------
    def _log(self, stage: str, message: str, progress: float | None = None) -> None:
        self._stage = stage
        self.reporter(stage, message, progress)

    def _on_download_progress(self, done: int, total: int) -> None:
        if total:
            pct = done / total
            self.reporter(self._stage, f"{self._stage.split('-')[-1]}: {done / 1e6:.1f} / {total / 1e6:.1f} MB", pct)

    # --- Pasos ----------------------------------------------------------------
    def _ensure_raw(self, role: str, raw: Path, url: SignedUrl | None) -> None:
        if raw.exists() and not (url and self.config.overwrite):
            self._log(f"download-{role}", f"{role}: uso crudo existente {raw}")
            return
        if url is None:
            raise DriveDownloadError(
                f"Falta el {role}: no existe {raw} y no se dio --{role}-url.\n"
                f"Descárgalo con el navegador (subcomando serve) y pásalo con --{role}-raw, "
                f"o guárdalo como {raw}."
            )
        self._log(f"download-{role}", f"{role}: descargando → {raw}")
        self.downloader.download(url, raw, overwrite=True)

    def _prepare_track(self, role: str, raw: Path, repaired: Path, url: SignedUrl | None) -> Path:
        detection = self.inspector.detect(raw, url.hints() if url else None)
        self._log("repair", f"{role}: {raw.name} tipo={detection.kind} reparable={'si' if detection.repairable else 'no'}")
        self._check_role(role, raw, detection)

        if detection.repairable:
            result = self.inspector.repair(raw, repaired, detection=detection, overwrite=True)
            self._log("repair", f"{role}: {result.summary()}")
            track = repaired
        elif detection.playable_as_is:
            shutil.copyfile(raw, repaired)
            self._log("repair", f"{role}: ya era reproducible; copiado a {repaired}")
            track = repaired
        else:
            raise DriveDownloadError(f"{role}: {raw} no es media reparable ({detection.reason})")

        info = MediaMuxer.probe(track)
        has_role = info is not None and (info.has_video if role == "video" else info.has_audio)
        if not has_role:
            raise DriveDownloadError(f"{role}: {track} no contiene una pista de {role} legible por ffprobe.")
        return track

    @staticmethod
    def _check_role(role: str, raw: Path, detection: Detection) -> None:
        if detection.role in {"audio", "video"} and detection.role != role:
            raise DriveDownloadError(
                f"{raw} parece {detection.role}, pero se pasó como {role}. "
                "¿Están invertidos los archivos o las URLs?"
            )
