#!/usr/bin/env python3
"""Descarga videos de Google Drive de solo visualización. Ver script/drive-download.md."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from drive_download.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
