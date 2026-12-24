"""Pruebas de lectura y exportación multiformato (PNG, JPG, PDF, PSD, AI)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from io_formats.converter import FormatIOError, load_image_any_format, save_image_any_format


def _sample_rgba(w: int = 64, h: int = 48) -> np.ndarray:
    arr = np.full((h, w, 4), (16, 24, 40, 255), dtype=np.uint8)
    arr[10:38, 12:52] = (249, 115, 22, 255)
    return arr


@pytest.mark.parametrize("ext", [".png", ".jpg", ".pdf", ".psd", ".ai"])
def test_save_and_load_roundtrip_all_formats(tmp_path: Path, ext: str) -> None:
    src = _sample_rgba(64, 48)
    target = tmp_path / f"salida{ext}"
    saved = save_image_any_format(src, target)
    assert saved.is_file() and saved.stat().st_size > 0

    loaded, meta = load_image_any_format(saved, dpi=150, check_ram=False)
    assert loaded.ndim == 3 and loaded.shape[2] == 4 and loaded.dtype == np.uint8
    assert loaded.shape[1] > 0 and loaded.shape[0] > 0
    assert meta.sha256

    if ext in (".png", ".psd"):
        # Sin pérdida exacta
        assert np.array_equal(loaded, src)


def test_reject_non_pdf_legacy_ai(tmp_path: Path) -> None:
    legacy_ai = tmp_path / "viejo.ai"
    legacy_ai.write_bytes(b"%!PS-Adobe-3.0\n%%EOF\n")
    with pytest.raises(FormatIOError, match="compatible"):
        load_image_any_format(legacy_ai, check_ram=False)


def test_save_blocked_on_protected_original_path(tmp_path: Path) -> None:
    orig = tmp_path / "original.png"
    save_image_any_format(_sample_rgba(), orig)
    orig_bytes = orig.read_bytes()

    with pytest.raises(FormatIOError, match="Bloqueado"):
        save_image_any_format(_sample_rgba(), orig, protected_paths=[orig])

    assert orig.read_bytes() == orig_bytes


def test_corrupt_jpeg_raises_format_io_error(tmp_path: Path) -> None:
    bad_jpg = tmp_path / "corrupto.jpg"
    bad_jpg.write_bytes(b"\xff\xd8\xffcorrupt_data")
    with pytest.raises(FormatIOError, match="JPEG corrupto"):
        load_image_any_format(bad_jpg, check_ram=False)


def test_save_and_reopen_kaiproof_from_jpg_and_psd(qtbot, tmp_path: Path) -> None:
    from unittest.mock import patch
    from PySide6.QtWidgets import QMessageBox
    from ui.main_window import MainWindow

    p_jpg = tmp_path / "o.jpg"
    p_psd = tmp_path / "c.psd"
    save_image_any_format(_sample_rgba(40, 32), p_jpg)
    save_image_any_format(_sample_rgba(40, 32), p_psd)

    win = MainWindow()
    qtbot.addWidget(win)
    win._load_original_file(p_jpg)
    win._load_corrected_file(p_psd)
    qtbot.waitUntil(lambda: win._diff_result is not None, timeout=3000)

    kp_path = tmp_path / "mix.kaiproof"
    with patch("ui.main_window.QFileDialog.getSaveFileName", return_value=(str(kp_path), "")), patch.object(
        QMessageBox, "information"
    ):
        win._on_save_project()
    assert kp_path.is_file()

    win2 = MainWindow()
    qtbot.addWidget(win2)
    with patch("ui.main_window.QFileDialog.getOpenFileName", return_value=(str(kp_path), "")):
        win2._on_open_project()
    qtbot.waitUntil(lambda: win2._diff_result is not None, timeout=3000)
    assert win2._diff_result.width == 40 and win2._diff_result.height == 32
