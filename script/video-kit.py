#!/usr/bin/env python3
"""video-kit: abre una interfaz local para descargar videos. Ver README.md."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from video_kit.config import AppConfig  # noqa: E402
from video_kit.server import serve  # noqa: E402


def main() -> int:
    defaults = AppConfig()
    parser = argparse.ArgumentParser(description="Interfaz local para descargar videos.")
    parser.add_argument("--port", type=int, default=defaults.port, help=f"Default: {defaults.port}")
    parser.add_argument("--downloads", type=Path, default=defaults.downloads_dir, help="Carpeta de descargas.")
    parser.add_argument("--workers", type=int, default=defaults.max_workers, help="Descargas simultáneas.")
    parser.add_argument("--cookies", type=Path, help="cookies.txt para videos que piden iniciar sesión.")
    args = parser.parse_args()

    if args.cookies and not args.cookies.is_file():
        parser.error(f"No existe {args.cookies}")
    config = AppConfig(
        port=args.port,
        downloads_dir=args.downloads.resolve(),
        max_workers=args.workers,
        cookies_file=args.cookies,
    )
    serve(config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
