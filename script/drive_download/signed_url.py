"""URL firmada ``videoplayback`` de Google Drive."""

from __future__ import annotations

import datetime as dt
import re
import time
import urllib.parse
from pathlib import Path

from .errors import DriveDownloadError


def normalize_url(raw_url: str) -> str:
    """Limpia comillas, ``<...>``, enlaces Markdown y escapes de shell."""
    url = raw_url.strip().strip("'\"")
    markdown_match = re.search(r"\]\((https?://.*)\)\s*$", url)
    if markdown_match:
        url = markdown_match.group(1)
    url = url.strip("<>").strip()
    return re.sub(r"\\([^A-Za-z0-9])", r"\1", url)


class SignedUrl:
    """Envuelve la URL y expone sus parámetros útiles (clen, expire, ip, range...)."""

    def __init__(self, raw_url: str) -> None:
        self.url = normalize_url(raw_url)
        if not self.url.startswith(("http://", "https://")):
            raise DriveDownloadError("La URL debe empezar con http:// o https://.")

    @classmethod
    def from_arg(cls, value: str) -> "SignedUrl":
        """Acepta la URL literal o ``@archivo.txt`` con la URL dentro."""
        if value.startswith("@"):
            path = Path(value[1:])
            if not path.is_file():
                raise DriveDownloadError(f"No existe el archivo de URL: {path}")
            return cls(path.read_text(encoding="utf-8"))
        return cls(value)

    def __str__(self) -> str:
        return self.url

    # --- Parámetros -----------------------------------------------------------
    def param(self, key: str) -> str | None:
        query = urllib.parse.urlsplit(self.url).query
        values = urllib.parse.parse_qs(query, keep_blank_values=True).get(key)
        return values[0] if values else None

    def hints(self) -> dict[str, str]:
        query = urllib.parse.urlsplit(self.url).query
        parsed = urllib.parse.parse_qs(query, keep_blank_values=True)
        return {key: values[0] for key, values in parsed.items() if values}

    @property
    def clen(self) -> int | None:
        value = self.param("clen")
        return int(value) if value and value.isdigit() else None

    @property
    def expire(self) -> int | None:
        value = self.param("expire")
        return int(value) if value and value.isdigit() else None

    @property
    def signed_ip(self) -> str | None:
        return self.param("ip")

    @property
    def ip_family(self) -> int | None:
        ip = self.signed_ip or ""
        if ":" in ip:
            return 6
        if "." in ip:
            return 4
        return None

    @property
    def is_expired(self) -> bool:
        return self.expire is not None and time.time() > self.expire

    # --- Variantes ------------------------------------------------------------
    def with_param(self, key: str, value: str) -> "SignedUrl":
        """Reemplaza un parámetro sin re-codificar el resto (la firma depende de ello)."""
        split = urllib.parse.urlsplit(self.url)
        pattern = re.compile(rf"(^|&)({re.escape(key)}=)[^&]*")
        if pattern.search(split.query):
            query = pattern.sub(
                lambda match: f"{match.group(1)}{match.group(2)}{value}",
                split.query,
                count=1,
            )
        else:
            separator = "&" if split.query else ""
            query = f"{split.query}{separator}{key}={value}"
        return SignedUrl(
            urllib.parse.urlunsplit((split.scheme, split.netloc, split.path, query, split.fragment))
        )

    def with_range(self, start: int, end: int) -> "SignedUrl":
        return self.with_param("range", f"{start}-{end}")

    def full_range(self) -> "SignedUrl":
        if not self.clen:
            raise DriveDownloadError("La URL no tiene clen=; no puedo calcular el rango completo.")
        return self.with_range(0, self.clen - 1)

    # --- Diagnóstico ----------------------------------------------------------
    def diagnose(self) -> list[str]:
        lines = [
            f"host={urllib.parse.urlsplit(self.url).netloc}",
            f"mime={self.param('mime') or '(sin mime)'}",
            f"itag={self.param('itag') or '(sin itag)'}",
            f"range={self.param('range') or '(sin range)'}",
            f"clen={self.clen or '(sin clen)'}",
            f"ump={self.param('ump') or '0'}",
            f"ip={self.signed_ip or '(sin ip)'}",
        ]
        if self.expire:
            local = dt.datetime.fromtimestamp(self.expire).astimezone()
            lines.append(f"expire={self.expire} local={local.isoformat()}")
            if self.is_expired:
                lines.append("estado=EXPIRADA; vuelve a copiar la URL desde el navegador")
        else:
            lines.append("expire=(sin expire)")

        if self.ip_family == 6:
            lines.append("hint=firmada para IPv6; descarga desde la misma red (curl -6 / --ip-version 6).")
        elif self.ip_family == 4:
            lines.append("hint=firmada para IPv4; descarga desde la misma red (curl -4 / --ip-version 4).")
        return lines
