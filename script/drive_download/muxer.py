"""Inspección con ffprobe y unión de video + audio con ffmpeg (sin recodificar)."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import DriveDownloadConfig
from .errors import DriveDownloadError

MEDIA_SUFFIXES = {".mp4", ".m4a", ".mov", ".webm", ".mkv", ".aac", ".mp3"}


@dataclass
class MediaInfo:
    path: Path
    duration: float
    size: int
    video_codec: str | None
    audio_codec: str | None
    width: int | None
    height: int | None
    sample_rate: int | None
    channels: int | None

    @property
    def has_video(self) -> bool:
        return self.video_codec is not None

    @property
    def has_audio(self) -> bool:
        return self.audio_codec is not None

    def describe(self) -> str:
        streams = []
        if self.has_video:
            streams.append(f"video={self.video_codec} {self.width}x{self.height}")
        if self.has_audio:
            streams.append(f"audio={self.audio_codec} {self.sample_rate}Hz {self.channels}ch")
        return f"{self.path} | {', '.join(streams)} | duration={self.duration:.3f}s | size={self.size}"


class MediaMuxer:
    def __init__(self, config: DriveDownloadConfig | None = None) -> None:
        self.config = config or DriveDownloadConfig()

    @staticmethod
    def require_tools() -> None:
        for tool in ("ffmpeg", "ffprobe"):
            if shutil.which(tool) is None:
                raise DriveDownloadError(f"{tool} no está instalado o no está en PATH.")

    # --- ffprobe --------------------------------------------------------------
    @staticmethod
    def probe(path: Path) -> MediaInfo | None:
        path = Path(path)
        command = [
            "ffprobe", "-hide_banner", "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(path),
        ]
        completed = subprocess.run(command, check=False, text=True, capture_output=True)
        if completed.returncode != 0:
            return None
        try:
            data = json.loads(completed.stdout)
        except json.JSONDecodeError:
            return None

        duration = float(data.get("format", {}).get("duration") or 0)
        info = MediaInfo(path, duration, path.stat().st_size, None, None, None, None, None, None)
        for stream in data.get("streams", []):
            codec_type = stream.get("codec_type")
            if codec_type == "video" and info.video_codec is None:
                info.video_codec = stream.get("codec_name")
                info.width = stream.get("width")
                info.height = stream.get("height")
            elif codec_type == "audio" and info.audio_codec is None:
                info.audio_codec = stream.get("codec_name")
                info.sample_rate = int(stream["sample_rate"]) if stream.get("sample_rate") else None
                info.channels = stream.get("channels")

        if duration <= 0 or not (info.has_video or info.has_audio):
            return None
        return info

    def scan(self, media_dir: Path) -> list[MediaInfo]:
        media_dir = Path(media_dir)
        if not media_dir.is_dir():
            raise DriveDownloadError(f"No existe el directorio: {media_dir}")
        candidates = []
        for path in sorted(media_dir.iterdir()):
            if path.is_file() and path.suffix.lower() in MEDIA_SUFFIXES:
                info = self.probe(path)
                if info is not None:
                    candidates.append(info)
        return candidates

    # --- Selección automática -------------------------------------------------
    @staticmethod
    def _name_priority(path: Path, role: str) -> int:
        name = path.name.lower()
        if role == "video":
            if name == "video.mp4":
                return 0
            if "video-only" in name and "repaired" in name:
                return 1
            if name.endswith("-only.mp4"):
                return 2
            if "extracted" in name:
                return 3
            return 5
        if name == "audio.m4a":
            return 0
        if "audio-only" in name and "repaired" in name:
            return 1
        if "extracted" in name:
            return 3
        return 5

    def select(
        self,
        candidates: list[MediaInfo],
        video_path: Path | None = None,
        audio_path: Path | None = None,
    ) -> tuple[MediaInfo, MediaInfo]:
        max_diff = self.config.max_duration_diff

        if video_path:
            video = self.probe(video_path)
            if video is None or not video.has_video:
                raise DriveDownloadError(f"No es un video válido: {video_path}")
        else:
            videos = [item for item in candidates if item.has_video]
            if not videos:
                raise DriveDownloadError("No encontré ningún video válido.")
            video = min(
                videos,
                key=lambda item: (
                    self._name_priority(item.path, "video"),
                    -((item.width or 0) * (item.height or 0)),
                    -item.duration,
                    item.path.name,
                ),
            )

        if audio_path:
            audio = self.probe(audio_path)
            if audio is None or not audio.has_audio:
                raise DriveDownloadError(f"No es un audio válido: {audio_path}")
        else:
            compatible = [
                item for item in candidates
                if item.has_audio and not item.has_video and abs(item.duration - video.duration) <= max_diff
            ]
            if not compatible:
                raise DriveDownloadError(f"No encontré audio compatible con duración {video.duration:.3f}s.")
            audio = min(
                compatible,
                key=lambda item: (
                    self._name_priority(item.path, "audio"),
                    abs(item.duration - video.duration),
                    -item.size,
                    item.path.name,
                ),
            )

        diff = abs(video.duration - audio.duration)
        if diff > max_diff:
            raise DriveDownloadError(
                f"Audio y video no parecen pareja: diferencia de duración {diff:.3f}s "
                f"(máximo {max_diff}s; cambia max_duration_diff si es esperado)."
            )
        return video, audio

    # --- ffmpeg ---------------------------------------------------------------
    def _run_ffmpeg(self, args: list[str], output: Path, overwrite: bool) -> None:
        if output.exists() and not overwrite:
            raise DriveDownloadError(f"Ya existe {output}. Usa --overwrite u otro --output.")
        output.parent.mkdir(parents=True, exist_ok=True)
        temp = output.with_name(f"{output.stem}.part{output.suffix}")
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args, str(temp)]
        completed = subprocess.run(command, check=False, text=True, capture_output=True)
        if completed.returncode != 0:
            temp.unlink(missing_ok=True)
            raise DriveDownloadError(completed.stderr.strip() or "ffmpeg falló.")
        temp.replace(output)

    def remux(self, source: Path, output: Path, overwrite: bool | None = None) -> Path:
        """Reescribe el contenedor sin recodificar (p. ej. audio extraído → .m4a limpio)."""
        overwrite = self.config.overwrite if overwrite is None else overwrite
        self._run_ffmpeg(["-i", str(source), "-c", "copy"], Path(output), overwrite)
        return Path(output)

    def mux(self, video: MediaInfo, audio: MediaInfo, output: Path, overwrite: bool | None = None) -> MediaInfo:
        overwrite = self.config.overwrite if overwrite is None else overwrite
        args = [
            "-i", str(video.path), "-i", str(audio.path),
            "-map", "0:v:0", "-map", "1:a:0", "-c", "copy",
        ]
        if self.config.faststart:
            args += ["-movflags", "+faststart"]
        output = Path(output)
        self._run_ffmpeg(args, output, overwrite)

        final = self.probe(output)
        if final is None or not (final.has_video and final.has_audio):
            raise DriveDownloadError(f"El archivo final no tiene video y audio válidos: {output}")
        return final
