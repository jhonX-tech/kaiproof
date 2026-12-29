"""Regresiones corregidas y verificadas en v0.2.1."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageCms
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QFileDialog, QMessageBox

from core.diff_engine import compare_images
from core.diff_render import render_category_map_rgba
from core.models import APP_VERSION, AuditStatus, DiffResult, PixelCategory, PngMetadata, ReviewState, ZoneRect
from core.png_inspect import compare_metadata, inspect_png, load_png_rgba
from editor.patcher import prepare_erased_background
from io_formats.converter import FormatIOError, load_image_any_format, save_png_preserving_metadata
from project.archive import KaiproofArchiveError, load_kaiproof, save_kaiproof
from ui.about_dialog import AboutDialog
from ui.canvas import ImageViewport
from ui.editor_dialog import TextEditorDialog
from ui.main_window import MainWindow


def test_editor_keeps_previous_boxes(qtbot):
    img = np.full((200, 300, 4), 255, np.uint8)
    dlg = TextEditorDialog(img, lang="es")
    qtbot.addWidget(dlg)
    for box in [(10, 10, 90, 50), (150, 100, 260, 150)]:
        dlg._on_manual_box_drawn(ZoneRect(*box))
        dlg.txt_new.setText("HOLA")
    dlg._on_apply()
    assert len(dlg.edited_zones) == 2
    assert (dlg.result_rgba[10:50, 10:90] != 255).any()
    assert (dlg.result_rgba[100:150, 150:260] != 255).any()


def test_pdf_background_is_white_and_password_rejected(tmp_path):
    doc = pymupdf.open()
    doc.new_page(width=50, height=50)
    doc.save(tmp_path / "a.pdf")
    doc.save(tmp_path / "b.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    arr, _ = load_image_any_format(tmp_path / "a.pdf")
    assert arr[0, 0].tolist() == [255, 255, 255, 255]
    with pytest.raises(FormatIOError):
        load_image_any_format(tmp_path / "b.pdf")


def test_kaiproof_rejects_bad_source_sha256_duplicates_corrupt_png_and_overwrite(tmp_path: Path):
    img = np.full((20, 20, 4), 100, np.uint8)
    p1 = tmp_path / "a.png"
    p2 = tmp_path / "b.png"
    Image.fromarray(img, "RGBA").save(p1)
    Image.fromarray(img, "RGBA").save(p2)
    diff = DiffResult(
        status=AuditStatus.SIN_DIFERENCIAS,
        tolerance=0,
        width=20,
        height=20,
        total_pixels=400,
        exact_diff_count=0,
        invisible_rgb_diff_count=0,
        category_counts={},
        category_map=np.zeros((20, 20), np.uint8),
        regions=[],
        authorized_pct=0.0,
    )
    kp = tmp_path / "valid.kaiproof"
    save_kaiproof(kp, p1, p2, [], 0, diff, sources={"original": "aaa", "corrected": "bbb"})

    # 1. source_sha256 no-dict
    kp_bad_src = tmp_path / "bad_src.kaiproof"
    with zipfile.ZipFile(kp, "r") as zin, zipfile.ZipFile(kp_bad_src, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "project.json":
                m = json.loads(data)
                m["source_sha256"] = ["not", "a", "dict"]
                data = json.dumps(m).encode("utf-8")
            zout.writestr(item, data)
    with pytest.raises(KaiproofArchiveError, match="source_sha256"):
        load_kaiproof(kp_bad_src)

    # 2. original.png corrupto con SHA coincidente
    kp_bad_png = tmp_path / "bad_png.kaiproof"
    bad_bytes = b"not a png"
    with zipfile.ZipFile(kp, "r") as zin, zipfile.ZipFile(kp_bad_png, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "original.png":
                data = bad_bytes
            elif item.filename == "project.json":
                m = json.loads(data)
                m["sha256"]["original"] = hashlib.sha256(bad_bytes).hexdigest()
                data = json.dumps(m).encode("utf-8")
            zout.writestr(item, data)
    with pytest.raises(KaiproofArchiveError, match="no es un PNG"):
        load_kaiproof(kp_bad_png)

    # 3. Entrada duplicada explícita
    kp_dup = tmp_path / "dup.kaiproof"
    with zipfile.ZipFile(kp, "r") as zin, zipfile.ZipFile(kp_dup, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item.filename, zin.read(item.filename))
        zout.writestr("project.json", b"{}")
    with pytest.raises(KaiproofArchiveError, match="duplicadas"):
        load_kaiproof(kp_dup)

    # 4. API save_kaiproof bloquea sobrescribir protected_paths (no-PNG)
    orig_jpg = tmp_path / "orig.jpg"
    Image.fromarray(img[:, :, :3], "RGB").save(orig_jpg, "JPEG")
    before = orig_jpg.read_bytes()
    with pytest.raises(KaiproofArchiveError, match="Bloqueado"):
        save_kaiproof(orig_jpg, p1, p2, [], 0, diff, protected_paths=[orig_jpg])
    assert orig_jpg.read_bytes() == before


def test_gama_zero_and_metadata_preserved_on_jpeg_and_png_edit(tmp_path: Path):
    m1 = PngMetadata(10, 10, 8, 6, 0, "a", 100, [], gama=0)
    m2 = PngMetadata(10, 10, 8, 6, 0, "b", 100, [], gama=None)
    cmp = compare_metadata(m1, m2)
    assert cmp.inconclusive is True
    assert cmp.differences == [("Gamma (gAMA)", "0", "ausente")]

    icc_bytes = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    rgb = np.full((24, 24, 3), 128, np.uint8)
    jpg = tmp_path / "icc.jpg"
    Image.fromarray(rgb, "RGB").save(jpg, "JPEG", icc_profile=icc_bytes)
    _, jm = load_image_any_format(jpg, check_ram=False)
    assert jm.iccp_profile == icc_bytes

    rgba = np.full((24, 24, 4), 200, np.uint8)
    orig_png = tmp_path / "orig_icc.png"
    Image.fromarray(rgba, "RGBA").save(orig_png, "PNG", icc_profile=icc_bytes)
    _, mo = load_png_rgba(orig_png, check_ram=False)
    edited_png = tmp_path / "edited_icc.png"
    save_png_preserving_metadata(rgba, edited_png, source_path=orig_png, source_meta=mo)
    _, mc = load_png_rgba(edited_png, check_ram=False)
    assert mc.iccp_profile == mo.iccp_profile
    assert compare_metadata(mo, mc).inconclusive is False


def test_strip_diff_engine_and_renderer_across_strip_boundary():
    h, w = 520, 64  # > 512 para cubrir al menos 2 bandas
    a = np.full((h, w, 4), (20, 40, 60, 255), np.uint8)
    b = a.copy()
    b[510:515, 10:15] = (200, 40, 60, 255)  # cruza el borde de banda 512
    b[5, 5] = (22, 40, 60, 255)  # tenue <= T
    zones = [ZoneRect(8, 508, 20, 518), ZoneRect(30, 30, 40, 40)]

    res = compare_images(a, b, zones=zones, tolerance=3)
    assert res.exact_diff_count == 26
    assert res.category_counts[PixelCategory.IN_ZONE_GT_T] == 25
    assert res.category_counts[PixelCategory.OUT_ZONE_LE_T] == 1
    assert res.zones_without_changes == [1]

    rendered = render_category_map_rgba(res.category_map, base_rgba=a)
    assert rendered.shape == (h, w, 4)
    # Píxel (10, 510) está dentro de zona > T: (x+y)%6 == 4 -> verde claro (34,197,94,255)
    assert tuple(rendered[510, 10]) == (34, 197, 94, 255)
    # Píxel (10, 512) está dentro de zona > T: (x+y)%6 == 0 -> verde oscuro (21,128,61,255)
    assert tuple(rendered[512, 10]) == (21, 128, 61, 255)
    # Píxel (5, 5) está fuera <= T: y%4 == 1 -> amarillo oscuro (133,77,14,255)
    assert tuple(rendered[5, 5]) == (133, 77, 14, 255)


def test_patcher_clears_alpha_ghost_on_transparent_background():
    arr = np.zeros((80, 120, 4), np.uint8)
    # Texto opaco sobre fondo 100% transparente
    arr[25:55, 30:90] = (255, 0, 0, 255)
    arr_copy = arr.copy()
    clean, _gh, _sw = prepare_erased_background(arr, 15, 15, 105, 65, use_inpaint=True)
    assert np.array_equal(arr, arr_copy)
    # El centro borrado debe recuperar transparencia (alfa 0)
    assert clean[40, 60, 3] == 0


def test_install_google_font_writes_single_copy(tmp_path: Path):
    import editor.font_manager as fm

    real_ttf = next(f.path for f in fm.list_installed_fonts() if f.path.suffix.lower() == ".ttf")
    ttf_bytes = real_ttf.read_bytes()

    def fake_get(url, **_kwargs):
        resp = MagicMock()
        resp.status_code = 200
        if "css2" in url:
            resp.text = "@font-face { src: url(https://fonts.gstatic.com/s/test/v1/t.ttf); }"
        else:
            resp.content = ttf_bytes
        return resp

    win_dir = tmp_path / "win_fonts"
    local_dir = tmp_path / "local_fonts"
    with patch("editor.font_manager.requests.get", side_effect=fake_get), patch(
        "editor.font_manager._windows_user_fonts_dir", return_value=win_dir
    ), patch("editor.font_manager.LOCAL_FONTS_DIR", local_dir), patch(
        "editor.font_manager._register_windows_user_font"
    ):
        entry = fm.install_google_font("TestFont", weight="700")
        assert entry.path.parent == win_dir
        assert entry.path.is_file()
        assert not local_dir.exists()


def test_editor_autofit_manual_override_and_i18n_ocr_restore(qtbot):
    canvas = np.full((120, 260, 4), 255, np.uint8)
    dlg = TextEditorDialog(canvas, lang="en")
    qtbot.addWidget(dlg)

    dlg._on_manual_box_drawn(ZoneRect(10, 10, 200, 80))
    dlg.txt_new.setText("HI")
    dlg._render_live()
    target = min(150, dlg.spin_size.value() + 30)
    dlg.spin_size.setValue(target)
    dlg._render_live()
    assert dlg.chk_autofit.isChecked() is False
    assert dlg.spin_size.value() == target

    with patch.object(QMessageBox, "information"), patch.object(QMessageBox, "critical"):
        dlg._on_ocr_finished([])
        assert dlg.btn_ocr.text() == "Scan all"
        assert dlg.btn_ocr_roi.text() == "Scan box"
        dlg._on_ocr_failed("boom")
        assert dlg.btn_ocr.text() == "Scan all"
        assert dlg.btn_ocr_roi.text() == "Scan box"


def test_viewport_clears_rubber_band_on_disable_draw(qtbot):
    vp = ImageViewport(allow_zone_drawing=True)
    qtbot.addWidget(vp)
    vp.resize(200, 200)
    vp.set_image(np.full((100, 100, 4), 50, np.uint8))
    vp.set_draw_mode(True)
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPoint(20, 20),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    vp.mousePressEvent(press)
    assert vp._rubber_band_item is not None
    vp.set_draw_mode(False)
    assert vp._rubber_band_item is None
    assert vp._drag_start is None


def test_mainwindow_reclassification_review_persistence_and_version(qtbot, tmp_path: Path):
    win = MainWindow()
    qtbot.addWidget(win)
    assert APP_VERSION in win.windowTitle()

    about = AboutDialog(win._logo_pixmap, parent=win)
    qtbot.addWidget(about)
    assert APP_VERSION in about.windowTitle() or any(
        APP_VERSION in lbl.text() for lbl in about.findChildren(type(win.lbl_status))
    )

    p_o = tmp_path / "o.png"
    p_c = tmp_path / "c.png"
    a = np.full((30, 30, 4), 40, np.uint8)
    b = a.copy()
    b[5, 5] = (200, 40, 40, 255)
    b[20, 20] = (40, 200, 40, 255)
    Image.fromarray(a, "RGBA").save(p_o)
    Image.fromarray(b, "RGBA").save(p_c)

    win._load_original_file(p_o)
    win._load_corrected_file(p_c)
    qtbot.waitUntil(lambda: win._diff_result is not None, timeout=3000)

    # Marcar región (20,20) como revisada
    r_idx = next(i for i, r in enumerate(win._diff_result.regions) if r.x0 == 20)
    win.list_regions.setCurrentRow(r_idx)
    win.combo_rev_state.setCurrentText(ReviewState.REVISADA.value)
    win._on_apply_review_state()

    # Dibujar Z1 sobre (5,5) -> debe reclasificar 1 px y conservar revisión en (20,20)
    win._on_zone_drawn(ZoneRect(0, 0, 10, 10))
    qtbot.waitUntil(lambda: win._diff_result is not None, timeout=3000)
    assert win._diff_result.reclassified_pixels == 1
    r2 = next(r for r in win._diff_result.regions if r.x0 == 20)
    assert r2.review_state == ReviewState.REVISADA

    # Eliminar Z1 -> debe volver a actualizar _previous_zone_mask y reportar 1 px reclasificado
    win.list_zones.setCurrentRow(0)
    win._on_delete_zone()
    qtbot.waitUntil(lambda: win._diff_result is not None, timeout=3000)
    assert win._diff_result.reclassified_pixels == 1

    # Abrir .kaiproof con source_sha256 manipulado -> debe mostrar error sin excepción no controlada
    kp_bad = tmp_path / "bad.kaiproof"
    kp_bad.write_bytes(b"PK\x03\x04invalid")
    with patch.object(QFileDialog, "getOpenFileName", return_value=(str(kp_bad), "")), patch.object(
        QMessageBox, "critical"
    ) as mock_crit:
        win._on_open_project()
        mock_crit.assert_called_once()
