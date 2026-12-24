"""Pruebas de persistencia .kaiproof (seguridad, atomicidad, SHA-256) e informes HTML/PNG."""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from core.diff_engine import compare_images
from core.models import REPORT_DISCLAIMER, ReviewState, ZoneRect
from core.png_inspect import compare_metadata, inspect_png, load_png_rgba
from project.archive import KaiproofArchiveError, load_kaiproof, save_kaiproof
from report.exporter import export_report


def _save_sample_pair(tmp_path: Path) -> tuple[Path, Path]:
    p_orig = tmp_path / "orig.png"
    p_corr = tmp_path / "corr.png"
    a = np.zeros((16, 16, 4), dtype=np.uint8)
    a[:, :] = (40, 80, 120, 255)
    b = a.copy()
    b[2, 2] = (200, 80, 120, 255)
    b[12, 12] = (40, 200, 120, 255)
    Image.fromarray(a, mode="RGBA").save(p_orig)
    Image.fromarray(b, mode="RGBA").save(p_corr)
    return p_orig, p_corr


def test_kaiproof_roundtrip_and_sha256_integrity(tmp_path: Path) -> None:
    p_orig, p_corr = _save_sample_pair(tmp_path)
    orig_arr, orig_meta = load_png_rgba(p_orig, check_ram=False)
    corr_arr, corr_meta = load_png_rgba(p_corr, check_ram=False)
    meta_cmp = compare_metadata(orig_meta, corr_meta)
    zones = [ZoneRect(0, 0, 6, 6, label="cabecera")]
    res = compare_images(orig_arr, corr_arr, zones=zones, tolerance=0, metadata_comparison=meta_cmp)
    res.regions[0].review_state = ReviewState.CORREGIR

    archive_path = tmp_path / "audit.kaiproof"
    save_kaiproof(archive_path, p_orig, p_corr, zones=zones, tolerance=0, diff_result=res)

    loaded = load_kaiproof(archive_path)
    assert loaded.original_bytes == p_orig.read_bytes()
    assert loaded.corrected_bytes == p_corr.read_bytes()
    assert loaded.zones == zones
    assert loaded.region_states[res.regions[0].region_id] == ReviewState.CORREGIR


def test_kaiproof_rejects_zip_slip_malicious_paths(tmp_path: Path) -> None:
    malicious = tmp_path / "evil.kaiproof"
    with zipfile.ZipFile(malicious, "w") as zf:
        zf.writestr("../escape.txt", "pwned")
    with pytest.raises(KaiproofArchiveError, match="maliciosa|traversal"):
        load_kaiproof(malicious)


def test_kaiproof_rejects_tampered_sha256(tmp_path: Path) -> None:
    p_orig, p_corr = _save_sample_pair(tmp_path)
    orig_arr, _ = load_png_rgba(p_orig, check_ram=False)
    corr_arr, _ = load_png_rgba(p_corr, check_ram=False)
    res = compare_images(orig_arr, corr_arr, zones=[], tolerance=0)

    archive_path = tmp_path / "tamper.kaiproof"
    save_kaiproof(archive_path, p_orig, p_corr, zones=[], tolerance=0, diff_result=res)

    # Reemplazar original.png dentro del ZIP sin actualizar project.json
    tampered = tmp_path / "tampered.kaiproof"
    with zipfile.ZipFile(archive_path, "r") as zin, zipfile.ZipFile(tampered, "w") as zout:
        for item in zin.infolist():
            data = b"corrupted" if item.filename == "original.png" else zin.read(item.filename)
            zout.writestr(item.filename, data)

    with pytest.raises(KaiproofArchiveError, match="SHA-256"):
        load_kaiproof(tampered)


def test_export_autonomous_html_and_map_png(tmp_path: Path) -> None:
    p_orig, p_corr = _save_sample_pair(tmp_path)
    orig_arr, orig_meta = load_png_rgba(p_orig, check_ram=False)
    corr_arr, corr_meta = load_png_rgba(p_corr, check_ram=False)
    meta_cmp = compare_metadata(orig_meta, corr_meta)
    zones = [ZoneRect(0, 0, 6, 6)]
    res = compare_images(orig_arr, corr_arr, zones=zones, tolerance=0, metadata_comparison=meta_cmp)

    out_html, out_png = export_report(
        tmp_path / "reporte.html",
        orig_meta=orig_meta,
        corr_meta=corr_meta,
        meta_cmp=meta_cmp,
        zones=zones,
        diff_result=res,
        base_rgba=orig_arr,
    )
    assert out_html.is_file()
    assert out_png.is_file()
    content = out_html.read_text(encoding="utf-8")
    assert REPORT_DISCLAIMER in content
    assert orig_meta.sha256 in content
    assert corr_meta.sha256 in content
    assert "http://" not in content and "https://" not in content
