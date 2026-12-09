"""Descarga de URLs firmadas: completa, por partes en paralelo o tal cual."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

from .config import DriveDownloadConfig
from .errors import DriveDownloadError
from .signed_url import SignedUrl

READ_CHUNK = 1024 * 1024
ProgressCallback = Callable[[int, int], None]  # (bytes_hechos, bytes_totales)


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


class SignedUrlDownloader:
    """Descarga con curl (por defecto) o urllib.

    Modos:
      - ``chunks``: divide ``clen`` en partes, descarga en paralelo, reanuda
        las partes completas y concatena (equivale a download_video_parts.sh).
      - ``full``: una sola petición con ``range=0-(clen-1)``.
      - ``as-is``: descarga la URL tal cual, con el range que traiga.
    """

    def __init__(
        self,
        config: DriveDownloadConfig | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> None:
        """``on_progress`` se llama tras cada parte; si lanza una excepción, cancela."""
        self.config = config or DriveDownloadConfig()
        self.on_progress = on_progress
        if self.config.backend == "curl" and shutil.which("curl") is None:
            log("aviso=curl no está instalado; uso urllib")
            self.config = self.config.updated(backend="urllib")

    # --- API pública ----------------------------------------------------------
    def download(
        self,
        url: SignedUrl,
        output: Path,
        mode: str | None = None,
        overwrite: bool | None = None,
    ) -> Path:
        mode = mode or self.config.download_mode
        overwrite = self.config.overwrite if overwrite is None else overwrite
        output = Path(output)

        if output.exists() and not overwrite:
            raise DriveDownloadError(f"{output} ya existe. Usa --overwrite u otro destino.")
        if url.is_expired:
            log("aviso=la URL parece expirada según expire=; probablemente responderá 403")

        output.parent.mkdir(parents=True, exist_ok=True)
        if mode == "chunks":
            self._download_chunks(url, output)
        elif mode == "full":
            self._fetch(url.full_range(), output)
        elif mode == "as-is":
            self._fetch(url, output)
        else:
            raise DriveDownloadError(f"Modo de descarga desconocido: {mode}")

        size = output.stat().st_size
        self._report(size, size)
        log(f"OK bytes={size} output={output}")
        return output

    def _report(self, done: int, total: int) -> None:
        if self.on_progress:
            self.on_progress(done, total)

    def preflight(self, url: SignedUrl, probe_dir: Path | None = None) -> None:
        """Pide 1 byte para comprobar firma, IP y red antes de descargar todo."""
        probe = Path(probe_dir or self.config.work_dir) / f".preflight-{threading.get_ident()}"
        probe.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._fetch(url.with_range(0, 0), probe, max_time=20, retries=0)
            log("preflight=OK")
        except DriveDownloadError as error:
            raise DriveDownloadError(f"preflight=FAIL\n{error}\n{self._ip_hint(url)}") from error
        finally:
            probe.unlink(missing_ok=True)

    # --- Por partes -----------------------------------------------------------
    def _download_chunks(self, url: SignedUrl, output: Path) -> None:
        clen = url.clen
        if not clen:
            raise DriveDownloadError("No pude leer clen= de la URL; usa --mode as-is.")

        chunk = self.config.chunk_size
        ranges = [(index, start, min(clen - 1, start + chunk - 1))
                  for index, start in enumerate(range(0, clen, chunk))]
        parts_dir = output.with_name(f".{output.name}.parts")

        log(
            f"total={clen} bytes chunk={chunk} partes={len(ranges)} jobs={self.config.jobs} "
            f"signed_ip={url.signed_ip or 'none'} ip={self._ip_mode(url)} backend={self.config.backend}"
        )
        if self.config.preflight:
            self.preflight(url, output.parent)
        parts_dir.mkdir(parents=True, exist_ok=True)

        done = 0
        done_bytes = 0
        lock = threading.Lock()
        self._report(0, clen)

        def worker(index: int, start: int, end: int) -> None:
            nonlocal done, done_bytes
            path = parts_dir / f"part_{index:06d}.bin"
            expected = end - start + 1
            if not (path.exists() and path.stat().st_size == expected):
                self._fetch(url.with_range(start, end), path)
                actual = path.stat().st_size
                if actual != expected:
                    path.unlink(missing_ok=True)
                    raise DriveDownloadError(
                        f"Parte incompleta {path.name}: esperaba {expected}, recibió {actual}"
                    )
            with lock:
                done += 1
                done_bytes += expected
                log(f"parte {done}/{len(ranges)} range={start}-{end}")
                self._report(done_bytes, clen)

        with ThreadPoolExecutor(max_workers=self.config.jobs) as pool:
            futures = [pool.submit(worker, *item) for item in ranges]
            try:
                for future in as_completed(futures):
                    future.result()
            except BaseException:
                for future in futures:
                    future.cancel()
                raise

        temp = output.with_name(f"{output.name}.part")
        with temp.open("wb") as dst:
            for index, _start, _end in ranges:
                with (parts_dir / f"part_{index:06d}.bin").open("rb") as src:
                    shutil.copyfileobj(src, dst, READ_CHUNK)

        if temp.stat().st_size != clen:
            raise DriveDownloadError(
                f"Tamaño final inválido: esperaba {clen}, recibió {temp.stat().st_size}"
            )
        temp.replace(output)
        if not self.config.keep_parts:
            shutil.rmtree(parts_dir, ignore_errors=True)

    # --- Una petición ---------------------------------------------------------
    def _fetch(
        self,
        url: SignedUrl,
        output: Path,
        max_time: int | None = None,
        retries: int | None = None,
    ) -> None:
        temp = output.with_name(f"{output.name}.tmp")
        try:
            if self.config.backend == "curl":
                self._fetch_curl(url, temp, max_time, retries)
            else:
                self._fetch_urllib(url, temp)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
        temp.replace(output)

    def _ip_mode(self, url: SignedUrl) -> str:
        mode = str(self.config.ip_version)
        if mode == "auto":
            family = url.ip_family
            return str(family) if family else "any"
        return mode

    def _fetch_curl(self, url: SignedUrl, temp: Path, max_time: int | None, retries: int | None) -> None:
        retries = self.config.retries if retries is None else retries
        command = [
            "curl", "--location", "--fail", "--silent", "--show-error",
            "--retry", str(retries), "--retry-delay", "2",
            "--connect-timeout", str(self.config.timeout),
            "--output", str(temp),
        ]
        if max_time:
            command += ["--max-time", str(max_time)]
        ip_mode = self._ip_mode(url)
        if ip_mode in {"4", "6"}:
            command.append(f"--ipv{ip_mode}")
        for name, value in self.config.headers.items():
            command += ["--header", f"{name}: {value}"]
        command.append(str(url))

        completed = subprocess.run(command, check=False, text=True, capture_output=True)
        if completed.returncode != 0:
            detail = completed.stderr.strip() or f"curl salió con código {completed.returncode}"
            raise DriveDownloadError(f"{detail}\n{self._ip_hint(url)}".strip())

    def _fetch_urllib(self, url: SignedUrl, temp: Path) -> None:
        request = urllib.request.Request(str(url), headers=self.config.headers)
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout) as response, temp.open("wb") as file:
                shutil.copyfileobj(response, file, READ_CHUNK)
        except urllib.error.HTTPError as error:
            body = error.read(1200).decode("utf-8", errors="replace").strip()
            message = f"HTTP {error.code}: {error.reason}"
            if body:
                message += f"\n{body}"
            if error.code == 403:
                message += f"\n{self._ip_hint(url)}"
            raise DriveDownloadError(message) from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise DriveDownloadError(f"Error de red: {getattr(error, 'reason', error)}") from error

    @staticmethod
    def _ip_hint(url: SignedUrl) -> str:
        if url.is_expired:
            return "Hint: la URL expiró; vuelve a copiarla desde DevTools."
        if url.ip_family == 6:
            return (
                f"Hint: la URL está firmada para IPv6 ({url.signed_ip}). Comprueba `curl -6 https://api64.ipify.org`; "
                "si falla, usa el servidor del navegador (subcomando serve)."
            )
        if url.signed_ip:
            return f"Hint: la URL está firmada para ip={url.signed_ip}; descarga desde esa misma IP/protocolo."
        return ""
