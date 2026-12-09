#!/usr/bin/env python3
"""Compatibilidad con el comando anterior; ahora genera H.264/AAC a 1080p."""

from pathlib import Path
import runpy
import sys


if __name__ == "__main__":
    sys.argv[1:1] = ["--format", "mp4"]
    runpy.run_path(str(Path(__file__).with_name("convert-videos.py")), run_name="__main__")
