"""Pruebas de aceptación explícitas para los casos P01–P17 y P20 de CASOS_P01-P20.md."""

from __future__ import annotations

import socket
import struct
import zlib
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QPointF
from PySide6.QtWidgets import QMessageBox

from core.diff_engine import compare_images
from core.diff_render import render_category_map_rgba
from core.models import AuditStatus, PixelCategory, ReviewState, ZoneRect
from core.png_inspect import compute_sha256, inspect_png, load_png_rgba, compare_metadata
from project.archive import KaiproofArchiveError, save_kaiproof
from report.exporter import export_report
from tests.test_png_inspect import _build_minimal_png
from ui.canvas import ImageViewport
from ui.main_window import MainWindow


def _save_rgba(path: Path, arr: np.ndarray, compress_level: int = 6) -> None:
    Image.fromarray(arr, mode="RGBA").save(path, format="PNG", compress_level=compress_level)


def test_p01_same_image_different_compression(tmp_path: Path) -> None:
    arr = np.random.default_rng(1).integers(0, 256, size=(16, 16, 4), dtype=np.uint8)
    p1 = tmp_path / "c1.png"
    p2 = tmp_path / "c9.png"
    _save_rgba(p1, arr, compress_level=1)
    _save_rgba(p2, arr, compress_level=9)
    a1, m1 = load_png_rgba(p1, check_ram=False)
    a2, m2 = load_png_rgba(p2, check_ram=False)
    res = compare_images(a1, a2, zones=[], metadata_comparison=compare_metadata(m1, m2))
    assert res.exact_diff_count == 0
    assert res.status == AuditStatus.SIN_DIFERENCIAS


def test_p02_single_pixel_changed_by_1_in_one_channel() -> None:
    orig = np.full((8, 8, 4), 100, dtype=np.uint8)
    corr = orig.copy()
    corr[3, 4, 1] = 101
    res = compare_images(orig, corr, zones=[], tolerance=0)
    assert res.exact_diff_count == 1


def test_p03_pixels_both_sides_of_all_four_zone_edges() -> None:
    orig = np.full((12, 12, 4), 50, dtype=np.uint8)
    corr = orig.copy()
    z = ZoneRect(4, 4, 8, 8)
    inside = [(4, 4), (4, 7), (7, 4), (7, 7)]
    outside = [(3, 5), (8, 5), (5, 3), (5, 8)]
    for y, x in inside + outside:
        corr[y, x, 0] = 200
    res = compare_images(orig, corr, zones=[z], tolerance=0)
    for y, x in inside:
        assert res.category_map[y, x] == PixelCategory.IN_ZONE_GT_T
    for y, x in outside:
        assert res.category_map[y, x] == PixelCategory.OUT_ZONE_GT_T


def test_p04_corners_and_last_row_column_detected() -> None:
    h, w = 10, 12
    orig = np.full((h, w, 4), 80, dtype=np.uint8)
    corr = orig.copy()
    pts = [(0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1), (h - 1, 5), (4, w - 1)]
    for y, x in pts:
        corr[y, x, 2] = 90
    res = compare_images(orig, corr, zones=[], tolerance=0)
    assert res.exact_diff_count == len(pts)


def test_p05_only_alpha_changes_detected() -> None:
    orig = np.full((6, 6, 4), 120, dtype=np.uint8)
    corr = orig.copy()
    corr[2, 2, 3] = 200
    res = compare_images(orig, corr, zones=[], tolerance=0)
    assert res.exact_diff_count == 1
    assert res.status == AuditStatus.DIFERENCIAS_FUERA_DE_ZONA


def test_p06_only_rgb_changes_with_alpha_zero_both() -> None:
    orig = np.zeros((6, 6, 4), dtype=np.uint8)
    corr = orig.copy()
    corr[1, 1] = (255, 10, 20, 0)
    res = compare_images(orig, corr, zones=[], tolerance=0)
    assert res.exact_diff_count == 0
    assert res.invisible_rgb_diff_count == 1
    assert res.status == AuditStatus.SIN_DIFERENCIAS
    assert any("alfa 0" in w for w in res.warnings)


def test_p07_no_zones_full_bg_shifted_by_2_with_t3() -> None:
    orig = np.full((10, 10, 4), 100, dtype=np.uint8)
    corr = orig.copy()
    corr[:, :, 0] = 102
    res = compare_images(orig, corr, zones=[], tolerance=3)
    assert res.status == AuditStatus.CAMBIOS_TENUES_FUERA_DE_ZONA
    assert np.all(res.category_map == PixelCategory.OUT_ZONE_LE_T)
    rendered = render_category_map_rgba(res.category_map)
    # Todos los píxeles en tonos amarillos (R > 120, G > 70, B < 30)
    assert np.all(rendered[:, :, 0] > 120)
    assert np.all(rendered[:, :, 2] < 30)


def test_p08_dimensions_differ_by_1px_stops_and_shows_both_sizes(qtbot, tmp_path: Path) -> None:
    p_orig = tmp_path / "10x10.png"
    p_corr = tmp_path / "11x10.png"
    _save_rgba(p_orig, np.zeros((10, 10, 4), dtype=np.uint8))
    _save_rgba(p_corr, np.zeros((10, 11, 4), dtype=np.uint8))

    win = MainWindow()
    qtbot.addWidget(win)
    win._load_original_file(p_orig)

    captured: list[str] = []
    with patch.object(QMessageBox, "critical", side_effect=lambda _p, _t, msg: captured.append(msg)):
        win._load_corrected_file(p_corr)

    assert len(captured) == 1
    assert "10×10" in captured[0] and "11×10" in captured[0]
    assert win._diff_result is None


def test_p09_different_color_profiles_identical_pixels_inconclusive(tmp_path: Path) -> None:
    p1 = tmp_path / "icc1.png"
    p2 = tmp_path / "icc2.png"
    iccp1 = b"P1\x00\x00" + zlib.compress(b"PROFILE_A" * 8)
    iccp2 = b"P2\x00\x00" + zlib.compress(b"PROFILE_B" * 8)
    p1.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"iCCP", iccp1)]))
    p2.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"iCCP", iccp2)]))
    a1, m1 = load_png_rgba(p1, check_ram=False)
    a2, m2 = load_png_rgba(p2, check_ram=False)
    res = compare_images(a1, a2, zones=[], metadata_comparison=compare_metadata(m1, m2))
    assert res.status == AuditStatus.NO_CONCLUYENTE


def test_p10_invalid_inputs_rejected_in_ui_without_crash(qtbot, tmp_path: Path) -> None:
    p16 = tmp_path / "16b.png"
    papng = tmp_path / "apng.png"
    ptrunc = tmp_path / "trunc.png"
    pjpg = tmp_path / "fake.png"

    p16.write_bytes(_build_minimal_png(4, 4, bit_depth=16, color_type=6))
    papng.write_bytes(_build_minimal_png(4, 4, extra_chunks=[(b"acTL", struct.pack(">II", 2, 0))]))
    ptrunc.write_bytes(_build_minimal_png(4, 4)[:-10])
    Image.new("RGB", (4, 4), (255, 0, 0)).save(pjpg, format="JPEG")

    win = MainWindow()
    qtbot.addWidget(win)
    errors: list[str] = []
    with patch.object(QMessageBox, "critical", side_effect=lambda _p, _t, msg: errors.append(msg)):
        for bad in (p16, papng, ptrunc, pjpg):
            win._load_original_file(bad)

    assert len(errors) == 4


def test_p11_10000_isolated_changes_no_pixels_lost_ui_usable(qtbot, tmp_path: Path) -> None:
    # 200x200 tablero ajedrezado = 10,000 píxeles aislados si usamos paso 2 en 200x200 (100x100 = 10,000)
    # Conectividad 8 une diagonales, así que usamos paso 2 en X y paso 2 en Y -> espaciados por 1 px vacío
    # En 200x200 con paso 2 en ambos ejes son 100*100 = 10,000 píxeles; en diagonal se tocan por esquina,
    # así que usamos paso 3 en X y paso 2 en Y sobre 300x200 = 10,000 componentes aislados!
    orig = np.full((200, 300, 4), 50, dtype=np.uint8)
    corr = orig.copy()
    corr[0:200:2, 0:300:3, 0] = 200  # exactamente 100 * 100 = 10,000 píxeles aislados

    p_orig = tmp_path / "o10k.png"
    p_corr = tmp_path / "c10k.png"
    _save_rgba(p_orig, orig)
    _save_rgba(p_corr, corr)

    win = MainWindow()
    qtbot.addWidget(win)
    win._load_original_file(p_orig)
    win._load_corrected_file(p_corr)
    qtbot.waitUntil(lambda: win._diff_result is not None, timeout=5000)

    res = win._diff_result
    assert res.exact_diff_count == 10_000
    assert sum(r.pixel_count for r in res.regions) == 10_000
    assert all(r.is_merged_block for r in res.regions)
    assert win.list_regions.count() == len(res.regions)
    assert win.list_regions.count() < 10_000  # agrupado por bloques para UI usable


def test_p12_originals_sha256_unchanged_after_full_flow(tmp_path: Path) -> None:
    p_orig = tmp_path / "orig.png"
    p_corr = tmp_path / "corr.png"
    a = np.full((12, 12, 4), 40, dtype=np.uint8)
    b = a.copy()
    b[1, 1, 0] = 200
    _save_rgba(p_orig, a)
    _save_rgba(p_corr, b)

    h_o = compute_sha256(p_orig)
    h_c = compute_sha256(p_corr)

    a_arr, m_o = load_png_rgba(p_orig, check_ram=False)
    b_arr, m_c = load_png_rgba(p_corr, check_ram=False)
    mc = compare_metadata(m_o, m_c)
    res = compare_images(a_arr, b_arr, zones=[ZoneRect(0, 0, 4, 4)], metadata_comparison=mc)
    save_kaiproof(tmp_path / "out.kaiproof", p_orig, p_corr, [ZoneRect(0, 0, 4, 4)], 0, res)
    export_report(tmp_path / "rep.html", m_o, m_c, mc, [ZoneRect(0, 0, 4, 4)], res, a_arr)

    assert compute_sha256(p_orig) == h_o
    assert compute_sha256(p_corr) == h_c


def test_p13_export_and_save_over_original_blocked(tmp_path: Path) -> None:
    p_orig = tmp_path / "orig.png"
    p_corr = tmp_path / "corr.png"
    a = np.full((10, 10, 4), 30, dtype=np.uint8)
    b = a.copy()
    b[0, 0, 0] = 90
    _save_rgba(p_orig, a)
    _save_rgba(p_corr, b)
    orig_bytes = p_orig.read_bytes()

    a_arr, m_o = load_png_rgba(p_orig, check_ram=False)
    b_arr, m_c = load_png_rgba(p_corr, check_ram=False)
    mc = compare_metadata(m_o, m_c)
    res = compare_images(a_arr, b_arr, zones=[], metadata_comparison=mc)

    with pytest.raises(KaiproofArchiveError, match="Bloqueado"):
        save_kaiproof(p_orig, p_orig, p_corr, [], 0, res)

    with pytest.raises(ValueError, match="Bloqueado"):
        export_report(
            p_orig, m_o, m_c, mc, [], res, a_arr, protected_paths=[p_orig, p_corr]
        )

    # También bloquear si el PNG secundario (<stem>_mapa.png) colisiona con un original
    with pytest.raises(ValueError, match="Bloqueado"):
        export_report(
            tmp_path / "x.html",
            m_o,
            m_c,
            mc,
            [],
            res,
            a_arr,
            protected_paths=[tmp_path / "x_mapa.png"],
        )

    assert p_orig.read_bytes() == orig_bytes


def test_p14_save_close_and_reopen_preserves_counts_zones_and_reviews(qtbot, tmp_path: Path) -> None:
    p_orig = tmp_path / "o.png"
    p_corr = tmp_path / "c.png"
    a = np.full((16, 16, 4), 50, dtype=np.uint8)
    b = a.copy()
    b[2, 2, 0] = 200
    b[10, 10, 0] = 200
    _save_rgba(p_orig, a)
    _save_rgba(p_corr, b)

    win1 = MainWindow()
    qtbot.addWidget(win1)
    win1._load_original_file(p_orig)
    win1._on_zone_drawn(ZoneRect(0, 0, 5, 5))
    win1._load_corrected_file(p_corr)
    qtbot.waitUntil(lambda: win1._diff_result is not None, timeout=3000)

    win1.list_regions.setCurrentRow(0)
    win1.combo_rev_state.setCurrentText(ReviewState.CORREGIR.value)
    win1._on_apply_review_state()

    proj_path = tmp_path / "saved.kaiproof"
    save_kaiproof(proj_path, p_orig, p_corr, win1._zones, 0, win1._diff_result)
    orig_count = win1._diff_result.exact_diff_count
    win1.close()

    win2 = MainWindow()
    qtbot.addWidget(win2)
    with patch("ui.main_window.QFileDialog.getOpenFileName", return_value=(str(proj_path), "")):
        win2._on_open_project()
    qtbot.waitUntil(lambda: win2._diff_result is not None, timeout=3000)

    assert win2._diff_result.exact_diff_count == orig_count
    assert win2._zones == [ZoneRect(0, 0, 5, 5)]
    assert win2._diff_result.regions[0].review_state == ReviewState.CORREGIR


def test_p16_tildes_enie_and_long_paths(tmp_path: Path) -> None:
    deep = tmp_path / ("diseño_ñandú_" * 6) / "campaña_español"
    deep.mkdir(parents=True, exist_ok=True)
    p_orig = deep / "versión_original_ñ.png"
    p_corr = deep / "versión_corregida_áéíóú.png"
    a = np.full((8, 8, 4), 10, dtype=np.uint8)
    b = a.copy()
    b[1, 1, 0] = 50
    _save_rgba(p_orig, a)
    _save_rgba(p_corr, b)

    a_arr, m_o = load_png_rgba(p_orig, check_ram=False)
    b_arr, m_c = load_png_rgba(p_corr, check_ram=False)
    mc = compare_metadata(m_o, m_c)
    res = compare_images(a_arr, b_arr, zones=[ZoneRect(0, 0, 4, 4)], metadata_comparison=mc)
    save_kaiproof(deep / "proyecto_ñ.kaiproof", p_orig, p_corr, [ZoneRect(0, 0, 4, 4)], 0, res)
    html_p, png_p = export_report(deep / "informe_ñ.html", m_o, m_c, mc, [ZoneRect(0, 0, 4, 4)], res)
    assert html_p.is_file() and png_p.is_file()


def test_p17_viewport_zone_coordinates_exact_under_scale(qtbot) -> None:
    vp = ImageViewport(allow_zone_drawing=True)
    qtbot.addWidget(vp)
    vp.resize(400, 400)
    vp.set_image(np.zeros((100, 100, 4), dtype=np.uint8))
    for scale in (1.0, 1.25, 1.5):
        vp.set_zoom(scale)
        p_tl = vp.mapFromScene(QPointF(10.0, 20.0))
        p_br = vp.mapFromScene(QPointF(30.0, 50.0))
        s_tl = vp.mapToScene(p_tl)
        s_br = vp.mapToScene(p_br)
        assert round(s_tl.x()) == 10 and round(s_tl.y()) == 20
        assert round(s_br.x()) == 30 and round(s_br.y()) == 50


def test_p20_offline_zero_network_attempts(tmp_path: Path) -> None:
    def _deny(*_args, **_kwargs):
        raise AssertionError("Intento de conexión de red detectado en KaiProof")

    p_orig = tmp_path / "o.png"
    p_corr = tmp_path / "c.png"
    a = np.full((8, 8, 4), 20, dtype=np.uint8)
    b = a.copy()
    b[2, 2, 0] = 80
    _save_rgba(p_orig, a)
    _save_rgba(p_corr, b)

    with patch.object(socket, "socket", side_effect=_deny), patch.object(
        socket, "create_connection", side_effect=_deny
    ):
        a_arr, m_o = load_png_rgba(p_orig, check_ram=False)
        b_arr, m_c = load_png_rgba(p_corr, check_ram=False)
        mc = compare_metadata(m_o, m_c)
        res = compare_images(a_arr, b_arr, zones=[], metadata_comparison=mc)
        save_kaiproof(tmp_path / "offline.kaiproof", p_orig, p_corr, [], 0, res)
        export_report(tmp_path / "offline.html", m_o, m_c, mc, [], res)
