#!/usr/bin/env python3
"""Exporta videos únicos a MOV o MP4, H.264/AAC, hasta 1920×1080."""

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent.parent
EXTENSIONS = {".mkv", ".webm", ".mp4", ".mov", ".avi", ".m4v", ".flv", ".ts"}
YOUTUBE_ID = re.compile(r"\[([A-Za-z0-9_-]{11})\](?:\.f[\w-]+)?$")


@dataclass
class Video:
    path: Path
    codec: str
    width: int
    height: int
    audio: bool
    duration: float
    pixel_format: str
    audio_codec: str | None


def inspect(path: Path) -> Video | None:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(result.stdout)
    streams = data.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if video is None:
        return None
    return Video(path, video["codec_name"], video["width"], video["height"],
                 any(s["codec_type"] == "audio" for s in streams),
                 float(data["format"].get("duration", 0)), video.get("pix_fmt", ""),
                 next((s["codec_name"] for s in streams if s["codec_type"] == "audio"), None))


def identity(path: Path) -> str:
    match = YOUTUBE_ID.search(path.stem)
    if match:
        return match[1]
    # Fuera del esquema de yt-dlp, solo unir copias exactamente iguales.
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate(source: Video, output: Path) -> None:
    target = inspect(output)
    ratio = min(1, 1920 / source.width, 1080 / source.height)
    width = max(2, int(source.width * ratio) // 2 * 2)
    height = max(2, int(source.height * ratio) // 2 * 2)
    if (target is None or target.codec != "h264" or target.pixel_format != "yuv420p"
            or target.width > 1920 or target.height > 1080
            or abs(target.width - width) > 2 or abs(target.height - height) > 2
            or (source.audio and target.audio_codec != "aac")
            or target.audio != source.audio or target.duration <= 0
            or abs(target.duration - source.duration) > 1):
        raise ValueError(f"La salida no coincide con la fuente: {output}")


def convert(source: Video, destination: Path) -> None:
    # Publicar solo un archivo completo; limpiar temporales también al interrumpir.
    with tempfile.TemporaryDirectory(prefix=".convert-", dir=destination.parent) as temporary:
        output = Path(temporary) / f"output{destination.suffix}"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "warning", "-stats", "-nostdin", "-n",
            "-threads", "4", "-i", str(source.path), "-map", "0:v:0", "-map", "0:a:0?",
            "-map_metadata", "0", "-vf",
            "scale=w='min(iw,1920)':h='min(ih,1080)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-tag:v", "avc1", "-threads", "8",
            "-c:a", "aac", "-b:a", "192k", "-ac", "2",
            "-movflags", "+faststart", str(output),
        ], check=True)
        validate(source, output)
        # link falla si otra ejecución ya publicó el mismo destino.
        destination.hardlink_to(output)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path, default=ROOT / "videos-360")
    parser.add_argument("--format", choices=("mov", "mp4"), default="mov")
    parser.add_argument("-o", "--output", type=Path, help="Por defecto MOV/ o MP4/ según el formato.")
    parser.add_argument("--dry-run", action="store_true", help="Muestra la selección sin convertir.")
    args = parser.parse_args()
    for command in ("ffmpeg", "ffprobe"):
        if not shutil.which(command):
            parser.error(f"Se requiere {command} en PATH.")
    source = args.source.resolve()
    output = (args.output or ROOT / args.format.upper()).resolve()
    if not source.is_dir():
        parser.error(f"No existe la carpeta: {source}")
    if source == output:
        parser.error("La carpeta de salida debe ser distinta de la fuente.")

    selected: dict[str, Video] = {}
    failures = 0
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS or output in path.parents:
            continue
        try:
            video = inspect(path)
            if video is None:
                continue
            key = identity(path)
            previous = selected.get(key)
            # Preferir el merge con audio; después resolución y tamaño.
            rank = lambda v: (v.audio, v.width * v.height, v.path.stat().st_size)
            if previous is None or rank(video) > rank(previous):
                selected[key] = video
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
            print(f"Error inspeccionando {path}: {error}", file=sys.stderr)
            failures += 1

    print(f"Videos únicos: {len(selected)}", flush=True)
    if not selected:
        return 1
    if not args.dry_run:
        output.mkdir(parents=True, exist_ok=True)
    completed = 0
    for key, video in selected.items():
        stem = re.sub(r"\.f[\w-]+$", "", video.path.stem)
        # Un ID o hash en cada nombre evita colisiones entre títulos iguales.
        name = stem if YOUTUBE_ID.search(stem) else f"{stem[:120]} [{key}]"
        destination = output / f"{name}.{args.format}"
        print(f"{video.path} -> {destination}", flush=True)
        if args.dry_run:
            continue
        try:
            if destination.exists():
                validate(video, destination)
                print("  Ya existe y es válido; omitido.", flush=True)
            else:
                convert(video, destination)
                print("  Completado.", flush=True)
            completed += 1
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
            print(f"Error convirtiendo {video.path}: {error}", file=sys.stderr)
            failures += 1
    if args.dry_run:
        print(f"{len(selected)} conversiones previstas; {failures} errores.", flush=True)
    else:
        print(f"{completed} {args.format.upper()} disponibles; {failures} errores.", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrumpido. Ejecuta de nuevo para procesar los pendientes.", file=sys.stderr)
        sys.exit(130)
