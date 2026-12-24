"""Pruebas del inspector PNG pre-decodificación, metadatos y control de memoria."""

from __future__ import annotations

import io
import struct
import zlib
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from core.models import RAM_BYTES_PER_PIXEL, RAM_RESERVE_BYTES
from core.png_inspect import (
    PNG_SIGNATURE,
    InsufficientMemoryError,
    PngValidationError,
    compare_metadata,
    inspect_png,
    load_png_rgba,
)


def _make_chunk(chunk_type: bytes, data: bytes) -> bytes:
    length = struct.pack(">I", len(data))
    crc = struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)
    return length + chunk_type + data + crc


def _build_minimal_png(
    width: int = 4,
    height: int = 4,
    bit_depth: int = 8,
    color_type: int = 6,
    extra_chunks: list[tuple[bytes, bytes]] | None = None,
) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    # 1 scanline = filter byte (0) + width * channels * (bit_depth // 8)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    row_bytes = 1 + width * channels * max(1, bit_depth // 8)
    raw = b"\x00" * (row_bytes * height)
    idat = zlib.compress(raw)

    parts = [PNG_SIGNATURE, _make_chunk(b"IHDR", ihdr)]
    if extra_chunks:
        for ctype, cdata in extra_chunks:
            parts.append(_make_chunk(ctype, cdata))
    parts.append(_make_chunk(b"IDAT", idat))
    parts.append(_make_chunk(b"IEND", b""))
    return b"".join(parts)


def _make_exif_orientation(orientation: int, endian: str = "<") -> bytes:
    ifd_offset = 8
    header = (b"II" if endian == "<" else b"MM") + struct.pack(f"{endian}HI", 42, ifd_offset)
    entry = struct.pack(f"{endian}HHI", 0x0112, 3, 1) + struct.pack(f"{endian}HH", orientation, 0)
    return header + struct.pack(f"{endian}H", 1) + entry + struct.pack(f"{endian}I", 0)


def test_reject_disguised_jpeg_as_png(tmp_path: Path) -> None:
    p = tmp_path / "falso.png"
    img = Image.new("RGB", (8, 8), (255, 0, 0))
    img.save(p, format="JPEG")
    with pytest.raises(PngValidationError, match="firma estándar PNG"):
        inspect_png(p)


def test_reject_truncated_png(tmp_path: Path) -> None:
    data = _build_minimal_png(4, 4)
    p = tmp_path / "truncado.png"
    p.write_bytes(data[:-10])
    with pytest.raises(PngValidationError, match="truncado|corrupto"):
        inspect_png(p)


def test_reject_16bit_png(tmp_path: Path) -> None:
    data = _build_minimal_png(4, 4, bit_depth=16, color_type=6)
    p = tmp_path / "16bit.png"
    p.write_bytes(data)
    with pytest.raises(PngValidationError, match="16 bits"):
        inspect_png(p)


def test_reject_apng_actl(tmp_path: Path) -> None:
    actl = struct.pack(">II", 2, 0)
    data = _build_minimal_png(4, 4, extra_chunks=[(b"acTL", actl)])
    p = tmp_path / "animado.png"
    p.write_bytes(data)
    with pytest.raises(PngValidationError, match="APNG"):
        inspect_png(p)


def test_reject_cicp_chunk(tmp_path: Path) -> None:
    cicp = bytes([1, 1, 0, 1])
    data = _build_minimal_png(4, 4, extra_chunks=[(b"cICP", cicp)])
    p = tmp_path / "cicp.png"
    p.write_bytes(data)
    with pytest.raises(PngValidationError, match="cICP"):
        inspect_png(p)


def test_reject_over_80mp_before_decode(tmp_path: Path) -> None:
    # 10000 x 8001 = 80,010,000 > 80,000,000 (solo cabecera IHDR, sin decodificar)
    ihdr = struct.pack(">IIBBBBB", 10000, 8001, 8, 6, 0, 0, 0)
    raw = PNG_SIGNATURE + _make_chunk(b"IHDR", ihdr) + _make_chunk(b"IEND", b"")
    p = tmp_path / "gigante.png"
    p.write_bytes(raw)
    with pytest.raises(PngValidationError, match="80 MP"):
        inspect_png(p)


def test_insufficient_ram_rejected_before_decode(tmp_path: Path) -> None:
    p = tmp_path / "ok.png"
    Image.new("RGBA", (100, 100), (1, 2, 3, 255)).save(p)
    meta = inspect_png(p)

    class FakeVMem:
        available = RAM_BYTES_PER_PIXEL * meta.pixel_count + RAM_RESERVE_BYTES - 1

    with patch("core.png_inspect.psutil.virtual_memory", return_value=FakeVMem()):
        with pytest.raises(InsufficientMemoryError, match="RAM disponible insuficiente"):
            load_png_rgba(p, metadata=meta, check_ram=True)


def test_palette_and_trns_conversion_annotated_and_original_untouched(tmp_path: Path) -> None:
    p = tmp_path / "paleta.png"
    img = Image.new("P", (4, 4))
    img.putpalette([255, 0, 0, 0, 255, 0] + [0] * (254 * 3))
    img.info["transparency"] = 0
    img.save(p, format="PNG")
    before_bytes = p.read_bytes()

    arr, meta = load_png_rgba(p, check_ram=False)
    assert arr.shape == (4, 4, 4)
    assert arr.dtype == np.uint8
    assert any("Paleta" in c for c in meta.conversions)
    assert any("tRNS" in c for c in meta.conversions)
    assert p.read_bytes() == before_bytes


def test_grayscale_conversion_annotated(tmp_path: Path) -> None:
    p = tmp_path / "gris.png"
    Image.new("L", (4, 4), 128).save(p, format="PNG")
    arr, meta = load_png_rgba(p, check_ram=False)
    assert arr.shape == (4, 4, 4)
    assert any("Escala de grises" in c for c in meta.conversions)


def test_iccp_precedence_and_decompressed_comparison(tmp_path: Path) -> None:
    # Mismo perfil descomprimido (diferente nivel zlib) -> concluyente (no discrepa)
    profile = b"ICC_PROFILE_DATA_" * 10
    iccp_fast = b"TestICC\x00\x00" + zlib.compress(profile, level=1)
    iccp_best = b"TestICC\x00\x00" + zlib.compress(profile, level=9)
    # Distinto gAMA que debe ignorarse porque iCCP tiene precedencia
    p1 = tmp_path / "o.png"
    p2 = tmp_path / "c.png"
    p1.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"iCCP", iccp_fast), (b"gAMA", struct.pack(">I", 45455))]))
    p2.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"iCCP", iccp_best), (b"gAMA", struct.pack(">I", 50000))]))

    cmp_res = compare_metadata(inspect_png(p1), inspect_png(p2))
    assert cmp_res.inconclusive is False
    assert cmp_res.active_color_space == "iCCP"

    # Perfiles distintos -> No concluyente
    iccp_diff = b"TestICC\x00\x00" + zlib.compress(b"OTRO_PERFIL_" * 10)
    p3 = tmp_path / "c2.png"
    p3.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"iCCP", iccp_diff)]))
    cmp_diff = compare_metadata(inspect_png(p1), inspect_png(p3))
    assert cmp_diff.inconclusive is True


def test_srgb_and_untagged_assumes_srgb_with_warning(tmp_path: Path) -> None:
    p_srgb = tmp_path / "srgb.png"
    p_none = tmp_path / "none.png"
    p_srgb.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"sRGB", b"\x00")]))
    p_none.write_bytes(_build_minimal_png(4, 4))

    cmp_res = compare_metadata(inspect_png(p_srgb), inspect_png(p_none))
    assert cmp_res.inconclusive is False
    assert "sin etiqueta: se asume sRGB" in cmp_res.warnings


def test_srgb_vs_gama_is_inconclusive(tmp_path: Path) -> None:
    p_srgb = tmp_path / "srgb.png"
    p_gama = tmp_path / "gama.png"
    p_srgb.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"sRGB", b"\x00")]))
    p_gama.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"gAMA", struct.pack(">I", 45455))]))

    cmp_res = compare_metadata(inspect_png(p_srgb), inspect_png(p_gama))
    assert cmp_res.inconclusive is True


def test_exif_orientation_missing_defaults_to_1_and_mismatch_is_inconclusive(tmp_path: Path) -> None:
    p_none = tmp_path / "no_exif.png"
    p_or1 = tmp_path / "or1.png"
    p_or6 = tmp_path / "or6.png"

    p_none.write_bytes(_build_minimal_png(4, 4))
    p_or1.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"eXIf", _make_exif_orientation(1))]))
    p_or6.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"eXIf", _make_exif_orientation(6, endian=">"))]))

    assert compare_metadata(inspect_png(p_none), inspect_png(p_or1)).inconclusive is False
    cmp_mismatch = compare_metadata(inspect_png(p_none), inspect_png(p_or6))
    assert cmp_mismatch.inconclusive is True
    assert any("Orientación EXIF" in w for w in cmp_mismatch.warnings)
