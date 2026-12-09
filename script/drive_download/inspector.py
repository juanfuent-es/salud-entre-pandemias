"""Detecta qué contiene una descarga ``videoplayback`` y la repara.

Google Drive suele responder en UMP (``ump=1``): un contenedor de partes donde
las de tipo 21 (MEDIA) llevan el MP4 real. Renombrar a .mp4 no basta; hay que
extraer esas partes. También repara MP4 con prefijo/wrapper copiando sus boxes.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import BinaryIO

from .config import DriveDownloadConfig
from .errors import DriveDownloadError

UMP_PART_HEADER = 20
UMP_PART_MEDIA = 21
UMP_PART_MEDIA_END = 22
KNOWN_MP4_BOX_TYPES = {
    b"ftyp", b"moov", b"sidx", b"moof", b"mdat",
    b"styp", b"emsg", b"free", b"skip", b"uuid",
}
VIDEO_MARKERS = (b"vide", b"avc1", b"hvc1", b"hev1", b"av01", b"vp09")
AUDIO_MARKERS = (b"soun", b"mp4a", b"ac-3", b"ec-3", b"Opus")
GOOGLE_ITAG_HINTS = {
    "18": ("video", "mp4", "muxed"),
    "22": ("video", "mp4", "muxed"),
    "133": ("video", "mp4", "video-only"),
    "134": ("video", "mp4", "video-only"),
    "135": ("video", "mp4", "video-only"),
    "136": ("video", "mp4", "video-only"),
    "137": ("video", "mp4", "video-only"),
    "139": ("audio", "m4a", "audio-only"),
    "140": ("audio", "m4a", "audio-only"),
    "141": ("audio", "m4a", "audio-only"),
    "160": ("video", "mp4", "video-only"),
    "242": ("video", "webm", "video-only"),
    "243": ("video", "webm", "video-only"),
    "244": ("video", "webm", "video-only"),
    "247": ("video", "webm", "video-only"),
    "248": ("video", "webm", "video-only"),
    "249": ("audio", "webm", "audio-only"),
    "250": ("audio", "webm", "audio-only"),
    "251": ("audio", "webm", "audio-only"),
}


@dataclass
class Detection:
    kind: str
    extension: str
    playable_as_is: bool
    repairable: bool
    reason: str
    detail: dict[str, object] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def role(self) -> str:
        """``audio``, ``video`` o ``media`` (mezclado/desconocido)."""
        if self.kind.endswith("audio-only") or self.kind in {"mp4-audio", "mp3", "wav", "ogg"}:
            return "audio"
        if "video-only" in self.kind:
            return "video"
        return "media"


@dataclass
class Mp4Scan:
    valid: bool
    boxes: list[dict[str, object]]
    spans: list[tuple[int, int, str]]
    skipped_gaps: list[dict[str, object]]
    trailing_bytes: int
    error: str

    @property
    def repaired_size(self) -> int:
        return sum(size for _, size, _ in self.spans)


@dataclass
class UmpScan:
    valid: bool
    part_counts: dict[int, int]
    media_bytes: int
    media_sample: bytes
    first_media_offset: int | None
    error: str


@dataclass
class RepairResult:
    source: Path
    output: Path
    method: str  # ump | mp4-boxes
    stats: dict[str, int]

    def summary(self) -> str:
        details = "; ".join(f"{key}={value}" for key, value in self.stats.items())
        return f"reparado={self.output} metodo={self.method}; {details}; original intacto"


# --- Lectura binaria UMP ------------------------------------------------------
def _ump_varint_size(byte: int) -> int:
    leading_ones = 0
    for shift in range(4):
        if byte & (0x80 >> shift):
            leading_ones += 1
        else:
            break
    return leading_ones + 1


def read_ump_varint(file: BinaryIO) -> int | None:
    first = file.read(1)
    if not first:
        return None
    prefix = first[0]
    size = _ump_varint_size(prefix)
    rest = file.read(size - 1)
    if len(rest) != size - 1:
        raise EOFError("varint UMP incompleto")
    if size == 5:
        return int.from_bytes(rest, "little")
    shift = 8 - size
    value = prefix & ((1 << shift) - 1)
    for byte in rest:
        value |= byte << shift
        shift += 8
    return value


def _has_any(sample: bytes, markers: tuple[bytes, ...]) -> bool:
    return any(marker in sample for marker in markers)


def safe_slug(value: str) -> str:
    value = re.sub(r"[^a-z0-9._-]+", "-", value.strip().lower())
    value = re.sub(r"-{2,}", "-", value)
    return value.strip("-._") or "download"


def _unique(path: Path, stem: str, extension: str) -> Path:
    candidate = path.with_name(f"{stem}.{extension}")
    counter = 2
    while candidate.exists() and candidate != path:
        candidate = path.with_name(f"{stem}-{counter}.{extension}")
        counter += 1
    return candidate


class MediaInspector:
    """Inspecciona, propone nombres, repara y renombra descargas crudas."""

    def __init__(self, config: DriveDownloadConfig | None = None) -> None:
        self.config = config or DriveDownloadConfig()

    # --- Detección ------------------------------------------------------------
    def detect(self, path: Path, hints: dict[str, str] | None = None) -> Detection:
        path = self._require_file(path)
        hints = hints or {}
        with path.open("rb") as file:
            sample = file.read(self.config.sample_size)

        detail: dict[str, object] = {
            "size": path.stat().st_size,
            **{key: hints.get(key, "") for key in ("mime", "itag", "clen", "dur", "ump")},
        }
        warnings: list[str] = []

        if not sample:
            return Detection("empty", "bin", False, False, "El archivo está vacío.", detail, warnings)

        stripped = sample.lstrip()
        if stripped.startswith((b"<!doctype html", b"<!DOCTYPE html", b"<html")):
            return Detection("html", "html", False, False, "La respuesta parece HTML, no media (¿URL expirada o 403?).", detail, warnings)
        if stripped.startswith((b"{", b"[")):
            return Detection("json-or-text", "json", False, False, "La respuesta parece JSON/texto.", detail, warnings)
        if sample.startswith(b"\x1a\x45\xdf\xa3"):
            return Detection("webm", "webm", True, False, "Cabecera EBML/WebM al inicio.", detail, warnings)
        if sample.startswith(b"OggS"):
            return Detection("ogg", "ogg", True, False, "Cabecera Ogg al inicio.", detail, warnings)
        if sample.startswith(b"ID3") or sample[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"}:
            return Detection("mp3", "mp3", True, False, "Cabecera MP3 al inicio.", detail, warnings)
        if sample.startswith(b"RIFF") and sample[8:12] == b"WAVE":
            return Detection("wav", "wav", True, False, "Cabecera WAV al inicio.", detail, warnings)

        ump = self.scan_ump(path)
        if ump.valid:
            return self._detect_ump(ump, detail, warnings)

        ftyp_offset = sample.find(b"ftyp")
        if ftyp_offset >= 0:
            return self._detect_mp4(path, sample, ftyp_offset, hints, detail, warnings)

        itag = hints.get("itag", "")
        if itag in GOOGLE_ITAG_HINTS:
            media_type, extension, role = GOOGLE_ITAG_HINTS[itag]
            detail["itag_hint"] = {"media_type": media_type, "extension": extension, "role": role}
            warnings.append("No encontré cabecera limpia; esta clasificación viene del itag de la URL.")
            return Detection(f"{media_type}-{role}", extension, False, False, f"Hint de itag={itag}.", detail, warnings)

        mime = hints.get("mime", "")
        if mime:
            extension = mime.split("/")[-1].replace("mpeg", "mp3")
            warnings.append("No encontré cabecera limpia; esta clasificación viene del mime de la URL.")
            return Detection(mime, extension, False, False, f"Hint de mime={mime}.", detail, warnings)

        return Detection("unknown", "bin", False, False, "No reconocí una cabecera conocida.", detail, warnings)

    def _detect_ump(self, ump: UmpScan, detail: dict[str, object], warnings: list[str]) -> Detection:
        media_kind, _extension, media_detail = self.classify_mp4_sample(ump.media_sample)
        kind = {
            "mp4-audio": "ump-mp4-audio-only",
            "mp4-video-only": "ump-mp4-video-only",
        }.get(media_kind, f"ump-{media_kind}")
        detail.update(
            {
                "ump_part_counts": ump.part_counts,
                "ump_media_bytes": ump.media_bytes,
                "ump_first_media_offset": ump.first_media_offset,
                "media_after_ump": media_kind,
                **media_detail,
            }
        )
        if ump.error:
            detail["ump_error"] = ump.error
        warnings.append("El archivo está envuelto en UMP; renombrarlo no lo vuelve reproducible.")
        return Detection(
            kind, "raw", False, True,
            f"Respuesta UMP con media interna {media_kind}; hay que extraer las partes MEDIA.",
            detail, warnings,
        )

    def _detect_mp4(
        self,
        path: Path,
        sample: bytes,
        ftyp_offset: int,
        hints: dict[str, str],
        detail: dict[str, object],
        warnings: list[str],
    ) -> Detection:
        has_video = _has_any(sample, VIDEO_MARKERS)
        has_audio = _has_any(sample, AUDIO_MARKERS)
        box_start = max(0, ftyp_offset - 4)
        major_brand = sample[ftyp_offset + 4 : ftyp_offset + 8].decode("latin-1", errors="replace")
        detail.update(
            {
                "ftyp_offset": ftyp_offset,
                "major_brand": major_brand,
                "has_video_marker": has_video,
                "has_audio_marker": has_audio,
            }
        )

        if ftyp_offset == 4:
            if has_audio and not has_video:
                return Detection("mp4-audio", "m4a", True, False, "MP4 limpio con pista de audio.", detail, warnings)
            if has_video and not has_audio:
                warnings.append("Parece video-only; necesitarás el audio separado para el MP4 final.")
                return Detection("mp4-video-only", "mp4", True, False, "MP4 limpio con pista de video.", detail, warnings)
            return Detection("mp4", "mp4", True, False, "MP4 limpio al inicio del archivo.", detail, warnings)

        warnings.append(f"El box ftyp aparece en el byte {ftyp_offset}, no al inicio; renombrar no basta.")
        if hints.get("ump") == "1":
            warnings.append("La URL trae ump=1; la respuesta probablemente está envuelta/fraccionada.")

        kind = "wrapped-mp4"
        if has_video and not has_audio:
            kind = "wrapped-mp4-video-only"
        elif has_audio and not has_video:
            kind = "wrapped-mp4-audio-only"

        scan = self.scan_mp4_boxes(path, box_start)
        detail.update(
            {
                "mp4_start": box_start,
                "mp4_boxes_valid_from_start": scan.valid,
                "top_level_boxes": scan.boxes,
                "mp4_box_count": len(scan.spans),
                "mp4_skipped_gap_count": len(scan.skipped_gaps),
                "mp4_skipped_gap_bytes": sum(int(gap["size"]) for gap in scan.skipped_gaps),
                "mp4_trailing_bytes_skipped": scan.trailing_bytes,
                "repaired_size": scan.repaired_size,
            }
        )
        if scan.skipped_gaps:
            detail["mp4_skipped_gaps_sample"] = scan.skipped_gaps[:20]
        if scan.error:
            detail["mp4_parse_error"] = scan.error

        return Detection(
            kind, "raw", False, scan.valid and bool(scan.spans),
            f"Hay un MP4 interno ({major_brand}) cerca del byte {box_start}, pero con prefijo/wrapper.",
            detail, warnings,
        )

    @staticmethod
    def classify_mp4_sample(sample: bytes) -> tuple[str, str, dict[str, object]]:
        ftyp_offset = sample.find(b"ftyp")
        has_video = _has_any(sample, VIDEO_MARKERS)
        has_audio = _has_any(sample, AUDIO_MARKERS)
        detail: dict[str, object] = {
            "ftyp_offset": ftyp_offset,
            "has_video_marker": has_video,
            "has_audio_marker": has_audio,
        }
        if ftyp_offset >= 0:
            detail["major_brand"] = sample[ftyp_offset + 4 : ftyp_offset + 8].decode("latin-1", errors="replace")

        if has_audio and not has_video:
            return "mp4-audio", "m4a", detail
        if has_video and not has_audio:
            return "mp4-video-only", "mp4", detail
        if ftyp_offset >= 0:
            return "mp4", "mp4", detail
        if sample.startswith(b"\x1a\x45\xdf\xa3"):
            return "webm", "webm", detail
        return "unknown-media", "bin", detail

    # --- Escaneo UMP / MP4 ----------------------------------------------------
    def scan_ump(self, path: Path) -> UmpScan:
        sample_limit = self.config.sample_size
        part_counts: Counter[int] = Counter()
        media_sample = bytearray()
        media_bytes = 0
        first_media_offset: int | None = None

        def result(valid: bool, error: str) -> UmpScan:
            return UmpScan(valid, dict(part_counts), media_bytes, bytes(media_sample), first_media_offset, error)

        try:
            with path.open("rb") as file:
                while True:
                    part_type = read_ump_varint(file)
                    if part_type is None:
                        break
                    part_size = read_ump_varint(file)
                    if part_size is None:
                        return result(False, "Falta tamaño de parte UMP.")

                    part_counts[part_type] += 1
                    payload_offset = file.tell()
                    remaining = part_size

                    if part_type != UMP_PART_MEDIA:
                        file.seek(remaining, 1)
                        continue
                    if first_media_offset is None:
                        first_media_offset = payload_offset

                    prefix = file.read(1) if remaining else b""
                    if prefix:
                        remaining -= 1
                        if prefix != b"\x00":
                            media_bytes += 1
                            if len(media_sample) < sample_limit:
                                media_sample.extend(prefix)

                    media_bytes += remaining
                    to_sample = min(remaining, sample_limit - len(media_sample))
                    if to_sample > 0:
                        media_sample.extend(file.read(to_sample))
                        remaining -= to_sample
                    if remaining:
                        file.seek(remaining, 1)
        except (EOFError, OSError, ValueError) as error:
            return result(False, str(error))

        valid = (
            part_counts.get(UMP_PART_HEADER, 0) > 0
            and part_counts.get(UMP_PART_MEDIA, 0) > 0
            and bool(media_sample)
        )
        return result(valid, "")

    @staticmethod
    def _read_mp4_box(file: BinaryIO, position: int, file_size: int) -> tuple[int, str] | None:
        if position + 8 > file_size:
            return None
        file.seek(position)
        header = file.read(16)
        if len(header) < 8:
            return None

        box_size = int.from_bytes(header[:4], "big")
        box_type = header[4:8]
        if box_type not in KNOWN_MP4_BOX_TYPES:
            return None

        header_size = 8
        if box_size == 1:
            if len(header) < 16:
                return None
            box_size = int.from_bytes(header[8:16], "big")
            header_size = 16
        elif box_size == 0:
            box_size = file_size - position

        if box_size < header_size or position + box_size > file_size:
            return None
        return box_size, box_type.decode("latin-1")

    def scan_mp4_boxes(self, path: Path, start: int) -> Mp4Scan:
        max_gap = self.config.max_recoverable_gap
        size = path.stat().st_size
        boxes: list[dict[str, object]] = []
        spans: list[tuple[int, int, str]] = []
        skipped_gaps: list[dict[str, object]] = []
        position = start

        try:
            with path.open("rb") as file:
                while position < size:
                    hit = self._read_mp4_box(file, position, size)
                    if hit is None:
                        remaining = size - position
                        if remaining <= max_gap:
                            return Mp4Scan(True, boxes, spans, skipped_gaps, remaining, "")

                        for gap in range(1, min(max_gap, remaining) + 1):
                            hit = self._read_mp4_box(file, position + gap, size)
                            if hit is not None:
                                skipped_gaps.append({"offset": position, "size": gap})
                                position += gap
                                break
                        else:
                            return Mp4Scan(
                                False, boxes, spans, skipped_gaps, 0,
                                f"No encontré un box MP4 válido cerca del byte {position}.",
                            )

                    box_size, box_type = hit
                    if len(boxes) < 40:
                        boxes.append({"offset": position, "size": box_size, "type": box_type})
                    spans.append((position, box_size, box_type))
                    position += box_size
        except OSError as error:
            return Mp4Scan(False, boxes, spans, skipped_gaps, 0, str(error))

        return Mp4Scan(True, boxes, spans, skipped_gaps, 0, "")

    # --- Reparación -----------------------------------------------------------
    def repair(
        self,
        path: Path,
        output: Path | None = None,
        detection: Detection | None = None,
        overwrite: bool | None = None,
        force: bool = False,
    ) -> RepairResult:
        path = self._require_file(path)
        detection = detection or self.detect(path)
        overwrite = self.config.overwrite if overwrite is None else overwrite
        output = Path(output) if output else self.proposed_repair_path(path, detection)

        if not detection.repairable:
            raise DriveDownloadError(
                f"No detecté una reparación automática segura para {path} (tipo={detection.kind})."
            )
        if output.resolve() == path.resolve():
            raise DriveDownloadError("El destino no puede ser el mismo archivo original.")
        if output.exists() and not overwrite:
            raise DriveDownloadError(f"Destino ya existe: {output}. Usa --overwrite u otro --output.")
        if self.config.check_growing and not force and self.is_growing(path):
            raise DriveDownloadError("El archivo parece seguir creciendo. Espera a que termine o usa --force.")

        output.parent.mkdir(parents=True, exist_ok=True)
        if detection.kind.startswith("ump-"):
            stats = self._extract_ump_media(path, output)
            return RepairResult(path, output, "ump", stats)

        scan = self.scan_mp4_boxes(path, int(detection.detail["mp4_start"]))  # type: ignore[arg-type]
        stats = self._copy_mp4_boxes(path, output, scan)
        stats["gaps_saltados"] = len(scan.skipped_gaps)
        stats["trailing"] = scan.trailing_bytes
        return RepairResult(path, output, "mp4-boxes", stats)

    def _extract_ump_media(self, source: Path, target: Path) -> dict[str, int]:
        temp = target.with_name(f"{target.name}.part")
        part_counts: Counter[int] = Counter()
        media_bytes = 0
        try:
            with source.open("rb") as src, temp.open("wb") as dst:
                while True:
                    part_type = read_ump_varint(src)
                    if part_type is None:
                        break
                    part_size = read_ump_varint(src)
                    if part_size is None:
                        raise DriveDownloadError("Falta tamaño de parte UMP.")

                    part_counts[part_type] += 1
                    remaining = part_size
                    if part_type != UMP_PART_MEDIA:
                        src.seek(remaining, 1)
                        continue

                    prefix = src.read(1) if remaining else b""
                    if prefix:
                        remaining -= 1
                        if prefix != b"\x00":
                            dst.write(prefix)
                            media_bytes += 1

                    while remaining:
                        chunk = src.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise DriveDownloadError("Parte UMP truncada durante la extracción.")
                        dst.write(chunk)
                        media_bytes += len(chunk)
                        remaining -= len(chunk)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise

        temp.replace(target)
        return {
            "media_bytes": media_bytes,
            "media_parts": part_counts.get(UMP_PART_MEDIA, 0),
            "header_parts": part_counts.get(UMP_PART_HEADER, 0),
            "end_parts": part_counts.get(UMP_PART_MEDIA_END, 0),
        }

    def _copy_mp4_boxes(self, source: Path, target: Path, scan: Mp4Scan) -> dict[str, int]:
        if not scan.valid or not scan.spans:
            raise DriveDownloadError("No hay un conjunto de boxes MP4 válido para reparar.")

        temp = target.with_name(f"{target.name}.part")
        copied = skipped_sidx = written = 0
        try:
            with source.open("rb") as src, temp.open("wb") as dst:
                for offset, size, box_type in scan.spans:
                    if self.config.skip_sidx and box_type == "sidx":
                        skipped_sidx += 1
                        continue
                    src.seek(offset)
                    remaining = size
                    while remaining:
                        chunk = src.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise DriveDownloadError(f"Lectura incompleta en el byte {offset}.")
                        dst.write(chunk)
                        remaining -= len(chunk)
                        written += len(chunk)
                    copied += 1
        except BaseException:
            temp.unlink(missing_ok=True)
            raise

        temp.replace(target)
        return {"copied_boxes": copied, "skipped_sidx": skipped_sidx, "written_bytes": written}

    # --- Nombres y renombrado -------------------------------------------------
    @staticmethod
    def proposed_name(path: Path, detection: Detection) -> Path:
        stem = safe_slug(path.stem)
        kind = safe_slug(detection.kind)
        itag = str(detection.detail.get("itag") or "")
        parts = [stem]
        if kind not in stem:
            parts.append(kind)
        if itag and f"itag-{itag}" not in stem:
            parts.append(f"itag-{itag}")
        return _unique(path, ".".join(parts), detection.extension)

    @staticmethod
    def proposed_repair_path(path: Path, detection: Detection) -> Path:
        stem = safe_slug(path.stem)
        itag = str(detection.detail.get("itag") or "")
        role = {"audio": "audio-only", "video": "video-only"}.get(detection.role, "media")
        parts = [stem, role, "repaired"]
        if itag:
            parts.insert(2, f"itag-{itag}")
        extension = "m4a" if detection.role == "audio" else "mp4"
        return _unique(path, ".".join(parts), extension)

    def rename(self, path: Path, detection: Detection | None = None, force: bool = False) -> Path:
        path = self._require_file(path)
        detection = detection or self.detect(path)
        target = self.proposed_name(path, detection)
        if path == target:
            return path
        if target.exists():
            raise DriveDownloadError(f"Destino ya existe: {target}")
        if self.config.check_growing and not force and self.is_growing(path):
            raise DriveDownloadError("El archivo parece seguir creciendo. Espera a que termine o usa --force.")
        path.rename(target)
        return target

    # --- Utilidades -----------------------------------------------------------
    @staticmethod
    def is_growing(path: Path, wait: float = 1.0) -> bool:
        first = path.stat().st_size
        time.sleep(wait)
        return path.stat().st_size != first

    @staticmethod
    def _require_file(path: Path) -> Path:
        path = Path(path)
        if not path.exists():
            raise DriveDownloadError(f"No existe: {path}")
        if not path.is_file():
            raise DriveDownloadError(f"No es un archivo regular: {path}")
        return path

    @classmethod
    def report(cls, path: Path, detection: Detection, as_json: bool = False) -> str:
        target = cls.proposed_name(path, detection)
        repair_target = cls.proposed_repair_path(path, detection)
        if as_json:
            return json.dumps(
                {
                    "path": str(path),
                    "target": str(target),
                    "repair_target": str(repair_target),
                    "detection": asdict(detection),
                },
                ensure_ascii=False, indent=2, sort_keys=True,
            )

        lines = [
            f"archivo={path}",
            f"tamano={detection.detail.get('size')} bytes",
            f"tipo={detection.kind}",
            f"rol={detection.role}",
            f"extension_recomendada=.{detection.extension}",
            f"reproducible_tal_cual={'si' if detection.playable_as_is else 'no'}",
            f"reparable={'si' if detection.repairable else 'no'}",
            f"razon={detection.reason}",
            f"nombre_propuesto={target}",
        ]
        if detection.repairable:
            lines.append(f"salida_reparada_propuesta={repair_target}")
        detail = {key: value for key, value in detection.detail.items() if value not in ("", None)}
        if detail:
            lines.append("detalles=" + json.dumps(detail, ensure_ascii=False, sort_keys=True))
        lines += [f"advertencia={warning}" for warning in detection.warnings]
        return "\n".join(lines)
