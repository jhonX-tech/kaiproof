"""Inspección de cabecera y chunks PNG previa a la decodificación y carga segura a RGBA."""

from __future__ import annotations

import hashlib
import io
import struct
import zlib
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import psutil
from PIL import Image

from core.models import (
    APP_VERSION,
    MAX_MEGAPIXELS,
    RAM_BYTES_PER_PIXEL,
    RAM_RESERVE_BYTES,
    MetadataComparison,
    PngMetadata,
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

_SRGB_INTENTS = {
    0: "Perceptual",
    1: "Colorimétrico relativo",
    2: "Saturación",
    3: "Colorimétrico absoluto",
}


class PngValidationError(ValueError):
    """Error al validar la estructura, formato o límites de un archivo PNG."""


class InsufficientMemoryError(MemoryError):
    """Error cuando la RAM disponible no alcanza el mínimo requerido."""


def compute_sha256(path: Path) -> str:
    """Calcula el hash SHA-256 de un archivo leyendo por bloques sin modificarlo."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _parse_exif_orientation(exif_bytes: bytes) -> tuple[int, bool]:
    """Extrae la etiqueta Orientation (0x0112) de un chunk eXIf. Si falta, vale 1."""
    if len(exif_bytes) < 8:
        return 1, False

    byte_order = exif_bytes[:2]
    if byte_order == b"II":
        endian = "<"
    elif byte_order == b"MM":
        endian = ">"
    else:
        return 1, False

    magic = struct.unpack(f"{endian}H", exif_bytes[2:4])[0]
    if magic != 42:
        return 1, False

    ifd_offset = struct.unpack(f"{endian}I", exif_bytes[4:8])[0]
    if ifd_offset + 2 > len(exif_bytes):
        return 1, False

    num_entries = struct.unpack(f"{endian}H", exif_bytes[ifd_offset : ifd_offset + 2])[0]
    pos = ifd_offset + 2
    for _ in range(num_entries):
        if pos + 12 > len(exif_bytes):
            break
        tag, field_type, count, value_raw = struct.unpack(
            f"{endian}HHI4s", exif_bytes[pos : pos + 12]
        )
        if tag == 0x0112 and field_type == 3 and count >= 1:
            orientation = struct.unpack(f"{endian}H", value_raw[:2])[0]
            return orientation, True
        pos += 12

    return 1, False


def _parse_iccp(data: bytes) -> tuple[str, bytes]:
    """Extrae el nombre y los bytes descomprimidos del perfil ICC en un chunk iCCP."""
    nul_idx = data.find(b"\x00")
    if nul_idx < 0 or nul_idx + 2 > len(data):
        raise PngValidationError("Chunk iCCP inválido o truncado.")
    name = data[:nul_idx].decode("latin-1", errors="replace")
    compression_method = data[nul_idx + 1]
    if compression_method != 0:
        raise PngValidationError(f"Método de compresión iCCP no soportado: {compression_method}")
    compressed = data[nul_idx + 2 :]
    try:
        profile = zlib.decompress(compressed)
    except zlib.error as exc:
        raise PngValidationError(f"No se pudo descomprimir el perfil iCCP: {exc}") from exc
    return name, profile


def check_available_memory(pixel_count: int) -> None:
    """Verifica que exista RAM disponible >= 50 bytes * píxeles + 1 GB de reserva."""
    required = RAM_BYTES_PER_PIXEL * pixel_count + RAM_RESERVE_BYTES
    available = psutil.virtual_memory().available
    if available < required:
        req_mb = required / (1024 * 1024)
        avail_mb = available / (1024 * 1024)
        raise InsufficientMemoryError(
            f"RAM disponible insuficiente: se requieren {req_mb:.0f} MiB y hay {avail_mb:.0f} MiB libres."
        )


def inspect_png(path: str | Path) -> PngMetadata:
    """Lee firma, IHDR y chunks del PNG antes de decodificar píxeles."""
    p = Path(path)
    if not p.is_file():
        raise PngValidationError(f"El archivo no existe: {p}")

    file_size = p.stat().st_size
    if file_size < 8:
        raise PngValidationError("Archivo truncado o demasiado pequeño para ser un PNG.")

    hasher = hashlib.sha256()
    with p.open("rb") as f:
        sig = f.read(8)
        if sig != PNG_SIGNATURE:
            raise PngValidationError(
                "Formato no válido o disfrazado: falta la firma estándar PNG."
            )
        hasher.update(sig)

        ihdr_parsed = False
        saw_idat = False
        saw_iend = False
        chunks_present: list[str] = []

        width = height = bit_depth = color_type = interlace = 0
        iccp_name: Optional[str] = None
        iccp_profile: Optional[bytes] = None
        srgb_intent: Optional[int] = None
        gama: Optional[int] = None
        chrm: Optional[tuple[int, ...]] = None
        exif_orientation = 1
        has_exif_chunk = False
        has_exif_orientation_tag = False

        while True:
            header = f.read(8)
            if not header:
                break
            if len(header) < 8:
                raise PngValidationError("Archivo PNG truncado en cabecera de chunk.")
            hasher.update(header)

            length, chunk_type_bytes = struct.unpack(">I4s", header)
            chunk_type = chunk_type_bytes.decode("ascii", errors="replace")

            data = f.read(length)
            if len(data) != length:
                raise PngValidationError(
                    f"Archivo PNG truncado dentro del chunk '{chunk_type}'."
                )
            crc_bytes = f.read(4)
            if len(crc_bytes) != 4:
                raise PngValidationError(
                    f"Archivo PNG truncado en CRC del chunk '{chunk_type}'."
                )
            hasher.update(data)
            hasher.update(crc_bytes)

            expected_crc = struct.unpack(">I", crc_bytes)[0]
            actual_crc = zlib.crc32(chunk_type_bytes + data) & 0xFFFFFFFF
            if actual_crc != expected_crc:
                raise PngValidationError(
                    f"Archivo PNG corrupto o truncado: CRC inválido en chunk '{chunk_type}'."
                )

            chunks_present.append(chunk_type)

            if not ihdr_parsed:
                if chunk_type != "IHDR" or length != 13:
                    raise PngValidationError("El primer chunk del PNG debe ser IHDR válido.")
                width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(
                    ">IIBBBBB", data
                )
                if width <= 0 or height <= 0:
                    raise PngValidationError(f"Dimensiones PNG inválidas: {width}x{height}.")
                if width * height > MAX_MEGAPIXELS:
                    raise PngValidationError(
                        f"La imagen excede el límite de 80 MP ({width * height:,} píxeles)."
                    )
                if bit_depth == 16:
                    raise PngValidationError("PNG de 16 bits por canal rechazado (solo se admite 8 bits).")
                if bit_depth != 8:
                    raise PngValidationError(
                        f"Profundidad de color no admitida ({bit_depth} bits); solo se admite PNG de 8 bits."
                    )
                if comp != 0 or flt != 0:
                    raise PngValidationError("Método de compresión o filtrado PNG inválido.")
                if color_type not in (0, 2, 3, 4, 6):
                    raise PngValidationError(f"Tipo de color PNG inválido: {color_type}.")
                ihdr_parsed = True
                continue

            if chunk_type == "acTL":
                raise PngValidationError("APNG animado rechazado: KaiProof solo admite PNG estático.")
            if chunk_type == "cICP":
                raise PngValidationError(f"Chunk cICP detectado: no soportado en KaiProof v{APP_VERSION}.")
            if chunk_type == "IDAT":
                saw_idat = True
            elif chunk_type == "iCCP":
                iccp_name, iccp_profile = _parse_iccp(data)
            elif chunk_type == "sRGB":
                if length != 1:
                    raise PngValidationError("Chunk sRGB inválido.")
                srgb_intent = data[0]
            elif chunk_type == "gAMA":
                if length != 4:
                    raise PngValidationError("Chunk gAMA inválido.")
                gama = struct.unpack(">I", data)[0]
            elif chunk_type == "cHRM":
                if length != 32:
                    raise PngValidationError("Chunk cHRM inválido.")
                chrm = struct.unpack(">8I", data)
            elif chunk_type == "eXIf":
                has_exif_chunk = True
                exif_orientation, has_exif_orientation_tag = _parse_exif_orientation(data)
            elif chunk_type == "IEND":
                if length != 0:
                    raise PngValidationError("Chunk IEND inválido.")
                saw_iend = True
                break

    if not ihdr_parsed or not saw_idat or not saw_iend:
        raise PngValidationError("Archivo PNG truncado: faltan chunks obligatorios (IHDR/IDAT/IEND).")

    return PngMetadata(
        width=width,
        height=height,
        bit_depth=bit_depth,
        color_type=color_type,
        interlace=interlace,
        sha256=hasher.hexdigest(),
        file_size=file_size,
        chunks_present=chunks_present,
        iccp_name=iccp_name,
        iccp_profile=iccp_profile,
        srgb_intent=srgb_intent,
        gama=gama,
        chrm=chrm,
        exif_orientation=exif_orientation,
        has_exif_chunk=has_exif_chunk,
        has_exif_orientation_tag=has_exif_orientation_tag,
    )


def compare_metadata(orig: PngMetadata, corr: PngMetadata) -> MetadataComparison:
    """Compara metadatos de color y orientación según las reglas de precedencia."""
    warnings: list[str] = []
    differences: list[tuple[str, str, str]] = []
    inconclusive = False
    active_space = "sin_etiqueta"

    # 1. Orientación EXIF (si falta, vale 1)
    if orig.exif_orientation != corr.exif_orientation:
        inconclusive = True
        msg = (
            f"Orientación EXIF distinta: original={orig.exif_orientation}, "
            f"corregida={corr.exif_orientation}."
        )
        warnings.append(msg)
        differences.append(
            ("Orientación EXIF", str(orig.exif_orientation), str(corr.exif_orientation))
        )

    # 2. Precedencia de espacio de color: iCCP -> sRGB -> gAMA/cHRM
    has_iccp_o = orig.iccp_profile is not None
    has_iccp_c = corr.iccp_profile is not None

    has_srgb_o = orig.srgb_intent is not None
    has_srgb_c = corr.srgb_intent is not None

    if has_iccp_o or has_iccp_c:
        if has_iccp_o and has_iccp_c:
            active_space = "iCCP"
            if orig.iccp_profile != corr.iccp_profile:
                inconclusive = True
                h_o = hashlib.sha256(orig.iccp_profile or b"").hexdigest()[:12]
                h_c = hashlib.sha256(corr.iccp_profile or b"").hexdigest()[:12]
                warnings.append("Los perfiles ICC (iCCP) descomprimidos difieren entre sí.")
                differences.append(
                    (
                        "Perfil ICC (iCCP)",
                        f"{orig.iccp_name or 'sin nombre'} (sha256:{h_o})",
                        f"{corr.iccp_name or 'sin nombre'} (sha256:{h_c})",
                    )
                )
        else:
            inconclusive = True
            active_space = "discrepante"
            val_o = orig.iccp_name or "presente" if has_iccp_o else "ausente"
            val_c = corr.iccp_name or "presente" if has_iccp_c else "ausente"
            warnings.append("Solo una de las imágenes contiene perfil ICC (iCCP).")
            differences.append(("Perfil ICC (iCCP)", val_o, val_c))

    elif has_srgb_o or has_srgb_c:
        if has_srgb_o and has_srgb_c:
            active_space = "sRGB"
            if orig.srgb_intent != corr.srgb_intent:
                inconclusive = True
                warnings.append(
                    f"Intención sRGB distinta: original={orig.srgb_intent}, corregida={corr.srgb_intent}."
                )
                differences.append(
                    (
                        "Intención sRGB",
                        _SRGB_INTENTS.get(orig.srgb_intent, str(orig.srgb_intent)),
                        _SRGB_INTENTS.get(corr.srgb_intent, str(corr.srgb_intent)),
                    )
                )
        else:
            # sRGB en una imagen; comprobar si la otra no tiene ninguna etiqueta
            other_has_any = corr.has_any_color_tag if has_srgb_o else orig.has_any_color_tag
            if not other_has_any:
                active_space = "sRGB"
                warnings.append("sin etiqueta: se asume sRGB")
                differences.append(
                    (
                        "Etiqueta de color",
                        "sRGB" if has_srgb_o else "sin etiqueta (asume sRGB)",
                        "sRGB" if has_srgb_c else "sin etiqueta (asume sRGB)",
                    )
                )
            else:
                inconclusive = True
                active_space = "discrepante"
                warnings.append("Una imagen usa sRGB y la otra usa gAMA/cHRM sin sRGB.")
                differences.append(
                    (
                        "Espacio de color",
                        "sRGB" if has_srgb_o else "gAMA/cHRM",
                        "sRGB" if has_srgb_c else "gAMA/cHRM",
                    )
                )
    else:
        # Evaluar gAMA / cHRM
        has_gama_o = orig.gama is not None
        has_gama_c = corr.gama is not None
        has_chrm_o = orig.chrm is not None
        has_chrm_c = corr.chrm is not None

        if has_gama_o or has_gama_c or has_chrm_o or has_chrm_c:
            active_space = "gAMA/cHRM"
            if orig.gama != corr.gama:
                inconclusive = True
                warnings.append(
                    f"Gamma (gAMA) discrepante: original={orig.gama}, corregida={corr.gama}."
                )
                differences.append(
                    (
                        "Gamma (gAMA)",
                        str(orig.gama) if orig.gama is not None else "ausente",
                        str(corr.gama) if corr.gama is not None else "ausente",
                    )
                )
            if orig.chrm != corr.chrm:
                inconclusive = True
                warnings.append("Cromaticidad (cHRM) discrepante o presente en una sola imagen.")
                differences.append(
                    (
                        "Cromaticidad (cHRM)",
                        str(orig.chrm) if orig.chrm is not None else "ausente",
                        str(corr.chrm) if corr.chrm is not None else "ausente",
                    )
                )

    return MetadataComparison(
        inconclusive=inconclusive,
        warnings=warnings,
        differences=differences,
        active_color_space=active_space,
    )


def inject_png_metadata_chunks(png_bytes: bytes, source_png_path: Path) -> bytes:
    """Copia chunks de color/orientación (iCCP, sRGB, gAMA, cHRM, eXIf) del PNG origen tras IHDR."""
    preserve = {b"iCCP", b"sRGB", b"gAMA", b"cHRM", b"eXIf"}
    if not png_bytes.startswith(PNG_SIGNATURE):
        return png_bytes
    try:
        src_bytes = source_png_path.read_bytes()
    except OSError:
        return png_bytes
    if not src_bytes.startswith(PNG_SIGNATURE):
        return png_bytes

    extra_chunks: list[bytes] = []
    pos = 8
    while pos + 12 <= len(src_bytes):
        length = struct.unpack(">I", src_bytes[pos : pos + 4])[0]
        ctype = src_bytes[pos + 4 : pos + 8]
        end = pos + 12 + length
        if end > len(src_bytes):
            break
        if ctype in preserve:
            extra_chunks.append(src_bytes[pos:end])
        if ctype == b"IEND":
            break
        pos = end

    if not extra_chunks:
        return png_bytes

    # Insertar los chunks extra inmediatamente después del IHDR en png_bytes
    ihdr_len = struct.unpack(">I", png_bytes[8:12])[0]
    insert_at = 8 + 12 + ihdr_len
    if insert_at > len(png_bytes):
        return png_bytes

    # Omitir duplicados que Pillow pudiera haber escrito ya (ej. iCCP/sRGB/gAMA/cHRM/eXIf)
    out = bytearray(png_bytes[:insert_at])
    for chunk in extra_chunks:
        out.extend(chunk)
    pos = insert_at
    while pos + 12 <= len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        end = pos + 12 + length
        if end > len(png_bytes):
            out.extend(png_bytes[pos:])
            break
        if ctype not in preserve:
            out.extend(png_bytes[pos:end])
        if ctype == b"IEND":
            break
        pos = end
    return bytes(out)


def load_png_rgba(
    path: str | Path,
    metadata: Optional[PngMetadata] = None,
    check_ram: bool = True,
) -> tuple[np.ndarray, PngMetadata]:
    """Valida, verifica RAM y decodifica un PNG de 8 bits a arreglo RGBA uint8 sin modificar el archivo."""
    try:
        return _decode_png(path, metadata, check_ram)
    except (OSError, SyntaxError, zlib.error, Image.DecompressionBombError) as exc:
        raise PngValidationError(f"No se pudo decodificar el PNG: {exc}") from exc


def _decode_png(path, metadata, check_ram):
    p = Path(path)
    meta = metadata if metadata is not None else inspect_png(p)

    if check_ram:
        check_available_memory(meta.pixel_count)

    raw_bytes = p.read_bytes()
    with Image.open(io.BytesIO(raw_bytes)) as img:
        img.load()
        if img.size != (meta.width, meta.height):
            raise PngValidationError(
                f"Las dimensiones decodificadas {img.size} no coinciden con IHDR {(meta.width, meta.height)}."
            )

        conversions: list[str] = []
        has_trns = "tRNS" in meta.chunks_present
        if meta.color_type == 3:
            conversions.append("Paleta indexada convertida a RGBA")
        elif meta.color_type in (0, 4):
            conversions.append("Escala de grises convertida a RGBA")
        elif meta.color_type == 2:
            conversions.append("RGB convertido a RGBA")

        if has_trns:
            conversions.append("Transparencia tRNS aplicada y convertida a RGBA")

        meta.conversions = conversions
        rgba_img = img.convert("RGBA")
        arr = np.asarray(rgba_img, dtype=np.uint8).copy()

    return arr, meta
