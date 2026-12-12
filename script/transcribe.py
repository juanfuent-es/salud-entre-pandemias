#!/usr/bin/env python3
"""Transcribe audio or video files to TXT with faster-whisper (local, GPU if available).

Usage:
    .venv/bin/python script/transcribe.py OUT_DIR FILE [FILE ...]
    .venv/bin/python script/transcribe.py OUT_DIR FILE --model large-v3 --language es

Writes OUT_DIR/<file stem>.txt, one segment per line. Skips files whose TXT
already exists, so the command can be repeated after an interruption.
"""
from __future__ import annotations

import argparse
import glob
import os
import sys
import time
from pathlib import Path


def ensure_cuda_libs() -> None:
    """ctranslate2 needs the cuBLAS/cuDNN libs from the nvidia-* wheels on LD_LIBRARY_PATH."""
    if os.environ.get("_TRANSCRIBE_LIBS_SET"):
        return
    site = Path(sys.prefix) / "lib"
    libs = sorted(glob.glob(str(site / "python3*/site-packages/nvidia/*/lib")))
    if not libs:
        return
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = ":".join(libs + [env.get("LD_LIBRARY_PATH", "")]).rstrip(":")
    env["_TRANSCRIBE_LIBS_SET"] = "1"
    os.execve(sys.executable, [sys.executable, *sys.argv], env)


def load_audio(path: Path, sr: int = 16000):
    """Decode any audio/video file to 16 kHz mono float32 with ffmpeg (avoids PyAV version issues)."""
    import subprocess

    import numpy as np

    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(path),
           "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    raw = subprocess.run(cmd, check=True, stdout=subprocess.PIPE).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--model", default="large-v3")
    parser.add_argument("--language", default=None, help="Código ISO (es, en). Por defecto lo detecta.")
    parser.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    args = parser.parse_args()

    from faster_whisper import WhisperModel

    device = args.device
    if device == "auto":
        import ctranslate2
        device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
    compute = "float16" if device == "cuda" else "int8"
    print(f"Modelo {args.model} en {device} ({compute})", flush=True)
    model = WhisperModel(args.model, device=device, compute_type=compute)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    for src in args.files:
        out = args.out_dir / f"{src.stem}.txt"
        if out.exists():
            print(f"[omitido] {out} ya existe", flush=True)
            continue
        start = time.time()
        try:
            segments, info = model.transcribe(
                load_audio(src), language=args.language, beam_size=5, vad_filter=True,
                condition_on_previous_text=False,
            )
            print(f"[{src.name}] idioma {info.language} ({info.language_probability:.2f}), "
                  f"{info.duration / 60:.1f} min", flush=True)
            tmp = out.with_suffix(".txt.part")
            with tmp.open("w", encoding="utf-8") as fh:
                for seg in segments:
                    text = seg.text.strip()
                    if text:
                        fh.write(text + "\n")
            tmp.rename(out)
            print(f"[listo] {out} en {(time.time() - start) / 60:.1f} min", flush=True)
        except Exception as exc:  # keep going with the other files
            failures += 1
            print(f"[error] {src}: {exc}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    ensure_cuda_libs()
    sys.exit(main())
