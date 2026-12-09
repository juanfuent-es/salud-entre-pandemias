#!/usr/bin/env python3
"""Descarga videos 360 sin recodificar; permite conservar fuentes para inspección."""

import argparse
import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import sys


DEFAULT_URLS = [
    f"https://www.youtube.com/watch?v={video_id}"
    for video_id in (
        "XYrrlbItfPg", "NXEdasF57J8", "c9YRl7Yu-p8", "G4yaPWhmaM8",
        "WwRjPP-ANzs", "rG4jSz_2HDY",
    )
]
# yt-dlp expone projectionType de YouTube en format_note. No aceptar
# equi_threed_top_bottom: no demuestra una imagen equirectangular convencional.
NATIVE = r"(?i)\b(?:spherical|equi|equirectangular)\b"
VIDEO_FILTER = f"[format_note~='{NATIVE}']"
FORMAT = f"bv{VIDEO_FILTER}+ba/b{VIDEO_FILTER}"


def run_download(command: list[str]) -> tuple[int, bool]:
    """Conserva el progreso en vivo y detecta errores de selección."""
    unavailable = False
    with subprocess.Popen(command, stderr=subprocess.PIPE, text=True) as process:
        for line in process.stderr:
            print(line, end="", file=sys.stderr, flush=True)
            unavailable |= "Requested format is not available" in line
        return process.wait(), unavailable


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urls", nargs="*", help="Sin URLs usa los seis videos incluidos.")
    parser.add_argument("-o", "--output", type=Path, default=Path("videos-360"))
    parser.add_argument("--list-formats", action="store_true", help="Inspecciona sin descargar.")
    parser.add_argument("--simulate", action="store_true", help="Valida la selección sin descargar.")
    parser.add_argument(
        "--source", action="store_true",
        help="Descarga la mejor fuente sin filtrar proyección; conserva las pistas originales en sources/.",
    )
    parser.add_argument("--cookies-from-browser", metavar="BROWSER", help="Ejemplo: firefox o chrome.")
    args = parser.parse_args()
    destination = args.output / "sources" if args.source else args.output

    if importlib.util.find_spec("yt_dlp") is None:
        parser.error('Instala yt-dlp: python3 -m pip install -U "yt-dlp[default]"')
    if not (args.list_formats or args.simulate) and not shutil.which("ffmpeg"):
        parser.error("Instala FFmpeg y asegúrate de que esté en PATH.")

    command = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist"]
    if shutil.which("deno"):
        command += ["--js-runtimes", "deno"]
    elif shutil.which("node"):
        command += ["--js-runtimes", "node"]
    else:
        parser.error("Instala Deno o Node >=22 para resolver los desafíos de YouTube.")
    if args.cookies_from_browser:
        command += ["--cookies-from-browser", args.cookies_from_browser]

    if args.list_formats:
        command += ["--list-formats"]
    else:
        command += [
            "--format", "bv+ba/b" if args.source else FORMAT,
            "--merge-output-format", "mkv",
            "--continue", "--no-overwrites",
            "--progress", "--no-quiet",
            "--retries", "10", "--fragment-retries", "10",
            "--abort-on-unavailable-fragments",
            "--socket-timeout", "30",
            "--write-info-json",
            "--output", str(destination / "%(title).160B [%(id)s].%(ext)s"),
            "--print", "before_dl:%(id)s | %(format)s | %(width)s x %(height)s",
            "--print", "after_move:Archivo: %(filepath)s",
        ]
        if args.source:
            # El merge puede perder metadatos mesh. Retener el contenedor de video
            # servido por YouTube permite inspeccionar su proyección posteriormente.
            command += ["--keep-video"]
            print(
                "Modo fuente: conserva la proyección recibida, sin convertir a equirectangular. "
                "Se guardan también las pistas originales; requieren espacio adicional.",
                flush=True,
            )
        else:
            command += ["--remux-video", "mkv"]
        if args.simulate:
            command += ["--simulate"]
        else:
            # --print activa simulación implícita; habilitar la descarga explícitamente.
            command += ["--no-simulate", "--download-archive", str(destination / "archive.txt")]
            destination.mkdir(parents=True, exist_ok=True)

    failures = []
    # También separa enlaces pegados, como los dos primeros del mensaje original.
    urls = list(dict.fromkeys(
        url for value in (args.urls or DEFAULT_URLS)
        for url in re.split(r"(?=https?://)", value) if url
    ))
    try:
        for url in urls:
            print(f"\nProcesando: {url}", flush=True)
            code, unavailable = run_download([*command, "--", url])
            if code:
                failures.append(url)
                if unavailable and not args.list_formats and not args.source:
                    print(
                        "No hay una variante que coincida con el filtro equirectangular. "
                        "Formatos disponibles (mesh no equivale a equi):",
                        flush=True,
                    )
                    # Reutilizar runtime y autenticación sin las opciones de descarga.
                    diagnostic = command[:command.index("--format")]
                    subprocess.run([*diagnostic, "--list-formats", "--", url], check=False)
                    print(
                        "No se descargó una variante equirectangular. Usa --source para "
                        "conservar la mejor fuente en sources/ y analizarla. "
                        "Mesh o notas ausentes no permiten asumir una conversión EAC.",
                        file=sys.stderr,
                    )
                else:
                    print("No se completó; revisa el error anterior.", file=sys.stderr)
            elif not args.simulate and not args.list_formats:
                print(f"Completado o registrado previamente: {url}", flush=True)
    except KeyboardInterrupt:
        print("\nInterrumpido. Ejecuta de nuevo para reanudar.", file=sys.stderr)
        return 130
    if failures:
        print("\nVideos sin completar:\n" + "\n".join(failures), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
